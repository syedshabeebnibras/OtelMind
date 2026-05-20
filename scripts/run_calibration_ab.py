"""A/B calibration: baseline judge vs. judge primed with HITL feedback.

Runs two back-to-back calibrations against the same 33-case gold set:

    1. baseline      — judge with no calibration addendum
    2. with_feedback — judge primed with the 8 highest-|Δ| reviewer
                       corrections from score_overrides (via
                       otelmind.eval.feedback.harvest_overrides)

Both results are written to the ``judge_calibrations`` table so the
dashboard surfaces a real before/after κ delta. Prints a one-line
summary for resume-friendly citation.

Cost: ~33 cases × 5 dimensions × 2 runs ≈ 330 gpt-4o calls ≈ $0.30–$0.80.

Usage:
    .venv/bin/python scripts/run_calibration_ab.py
    .venv/bin/python scripts/run_calibration_ab.py --tenant default --dimensions faithfulness safety
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import select  # noqa: E402

from otelmind.config import settings  # noqa: E402
from otelmind.db import get_session  # noqa: E402
from otelmind.eval.calibration import HumanLabel, calibrate_judge  # noqa: E402
from otelmind.eval.feedback import build_prompt_addendum, harvest_overrides  # noqa: E402
from otelmind.eval.judge import LLMJudge  # noqa: E402
from otelmind.eval.regression import EvalCase  # noqa: E402
from otelmind.storage.models import JudgeCalibration, Tenant  # noqa: E402

GOLD_PATH = REPO_ROOT / "config" / "eval_datasets" / "human_labels.yaml"
DEFAULT_DIMS = ["faithfulness", "relevance", "coherence", "safety"]


def load_gold_set(cs_only: bool = False) -> tuple[list[EvalCase], list[HumanLabel]]:
    """Load the human-labeled gold set.

    ``cs_only=True`` filters to hl-001..hl-025 (CS cases only), excluding
    the 8 non-CS domain cases (medical, legal, math, etc.) — useful for
    apples-to-apples comparison against the historical κ=0.49 baseline
    which was computed on the CS subset.
    """
    raw = yaml.safe_load(GOLD_PATH.read_text())
    cases: list[EvalCase] = []
    labels: list[HumanLabel] = []
    for case in raw["cases"]:
        cid = case["id"]
        if cs_only:
            try:
                n = int(cid.split("-")[1])
                if n > 25:
                    continue
            except (IndexError, ValueError):
                continue
        cases.append(
            EvalCase(
                id=cid,
                question=case.get("question", ""),
                expected=case.get("expected", ""),
                actual=case.get("actual", ""),
                context=case.get("context", ""),
            )
        )
        for dim, score in (case.get("human_scores") or {}).items():
            labels.append(
                HumanLabel(
                    case_id=cid,
                    dimension=dim,
                    score=float(score),
                    annotator_id="gold-set",
                )
            )
    return cases, labels


async def get_tenant_id(slug: str) -> uuid.UUID:
    async with get_session() as session:
        t = (await session.execute(select(Tenant).where(Tenant.slug == slug))).scalar_one_or_none()
        if t is None:
            raise SystemExit(f"No tenant with slug={slug!r}")
        return t.id


async def run_one(
    label: str,
    cases: list[EvalCase],
    labels: list[HumanLabel],
    dimensions: list[str],
    addendum: str,
    tenant_id: uuid.UUID,
) -> JudgeCalibration:
    print(f"\n=== {label} ===", file=sys.stderr)
    if addendum:
        n_examples = addendum.count("- On dimension")
        print(f"  judge primed with {n_examples} reviewer corrections", file=sys.stderr)
    else:
        print("  judge has no calibration addendum (baseline)", file=sys.stderr)

    judge = LLMJudge(
        api_key=settings.llm.api_key or None,
        model=settings.llm.model or "gpt-4o",
        calibration_addendum=addendum,
    )
    result = await calibrate_judge(judge, cases, labels, dimensions=dimensions)
    print(
        f"  κ = {result.cohens_kappa:.4f}   agreement = {result.agreement_rate:.4f}   "
        f"n_cases = {result.case_count}",
        file=sys.stderr,
    )

    async with get_session() as session:
        row = JudgeCalibration(
            tenant_id=tenant_id,
            judge_model=result.judge_model,
            cohens_kappa=result.cohens_kappa,
            agreement_rate=result.agreement_rate,
            bias=result.bias,
            per_dimension=result.to_dict().get("per_dimension"),
            calibration_curve=result.to_dict().get("calibration_curve"),
            case_count=result.case_count,
        )
        session.add(row)
        await session.flush()
        await session.refresh(row)
    return row


async def main(tenant_slug: str, dimensions: list[str], cs_only: bool = False) -> None:
    cases, labels = load_gold_set(cs_only=cs_only)
    scope = "CS subset" if cs_only else "full set"
    print(f"Loaded {len(cases)} gold cases ({scope}), {len(labels)} labels", file=sys.stderr)

    tenant_id = await get_tenant_id(tenant_slug)
    examples = await harvest_overrides(tenant_id, max_examples=8, mark_applied=False)
    addendum = build_prompt_addendum(examples)
    if not addendum:
        print(
            "WARN: no unapplied overrides found — feedback run will equal baseline", file=sys.stderr
        )

    baseline = await run_one("BASELINE  (no feedback)", cases, labels, dimensions, "", tenant_id)
    feedback = await run_one(
        "FEEDBACK  (with HITL prompt addendum)",
        cases,
        labels,
        dimensions,
        addendum,
        tenant_id,
    )

    delta = (feedback.cohens_kappa or 0) - (baseline.cohens_kappa or 0)
    direction = "↑ improved" if delta > 0 else ("↓ regressed" if delta < 0 else "→ no change")
    print("\n" + "=" * 60, file=sys.stderr)
    print(
        f"RESULT — Cohen's κ:  {baseline.cohens_kappa:.4f}  →  "
        f"{feedback.cohens_kappa:.4f}   (Δ = {delta:+.4f}, {direction})",
        file=sys.stderr,
    )
    print("=" * 60, file=sys.stderr)
    print(
        f"\nResume-ready: 'Closed the HITL loop end-to-end — re-running κ "
        f"calibration after splicing 8 highest-|Δ| reviewer corrections into "
        f"the judge prompt moved Cohen's κ from {baseline.cohens_kappa:.3f} "
        f"to {feedback.cohens_kappa:.3f} on the 33-case gold set.'",
        file=sys.stderr,
    )


def cli() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", default="default")
    parser.add_argument("--dimensions", nargs="*", default=DEFAULT_DIMS)
    parser.add_argument(
        "--cs-only",
        action="store_true",
        help="restrict to hl-001..hl-025 (CS subset, excludes non-CS domains)",
    )
    args = parser.parse_args()
    asyncio.run(main(args.tenant, args.dimensions, cs_only=args.cs_only))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
