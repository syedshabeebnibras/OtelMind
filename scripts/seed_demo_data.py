"""Seed the dashboard with realistic demo data — no LLM credits required.

Generates traces, spans, token counts, and failure classifications
distributed over the last N days, with a realistic mix of services,
models, failure types, and a plausible failure-vs-success ratio.

Usage:
    .venv/bin/python scripts/seed_demo_data.py
    .venv/bin/python scripts/seed_demo_data.py --traces 5000 --days 14
    .venv/bin/python scripts/seed_demo_data.py --tenant default --wipe

All rows are tagged with the chosen tenant. Idempotent in the sense that
re-running adds more rows; pass --wipe to delete prior demo data for the
target tenant first.
"""

from __future__ import annotations

import argparse
import asyncio
import random
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from sqlalchemy import delete, select  # noqa: E402

from otelmind.db import get_session  # noqa: E402
from otelmind.storage.models import (  # noqa: E402
    FailureClassification,
    ScoreOverride,
    Span,
    Tenant,
    TokenCount,
    Trace,
    TraceScore,
)

SERVICES = [
    "support-bot",
    "code-review-agent",
    "research-assistant",
    "doc-summarizer",
    "data-analysis-agent",
    "customer-onboarding",
]

MODELS = [
    ("gpt-4o", "openai", 2.50 / 1_000_000, 10.00 / 1_000_000),
    ("gpt-4o-mini", "openai", 0.15 / 1_000_000, 0.60 / 1_000_000),
    ("claude-sonnet-4-20250514", "anthropic", 3.00 / 1_000_000, 15.00 / 1_000_000),
    ("claude-haiku-4-5-20251001", "anthropic", 1.00 / 1_000_000, 5.00 / 1_000_000),
]

# Weighted by realism — most traces succeed, some have one of a handful of
# failure modes. Mirrors the watchdog detectors in otelmind/watchdog/.
FAILURE_TYPES = [
    ("hallucination", 0.04),
    ("tool_misuse", 0.025),
    ("infinite_loop", 0.01),
    ("context_overflow", 0.015),
    ("semantic_drift", 0.02),
    ("cost_spike", 0.01),
    ("prompt_injection", 0.005),
]
FAILURE_RATE = sum(p for _, p in FAILURE_TYPES)  # ~12.5% of traces fail

SPAN_NAMES = [
    "agent.plan",
    "agent.execute",
    "tool.search",
    "tool.fetch_url",
    "tool.python_repl",
    "llm.completion",
    "memory.load",
    "memory.store",
]

# Judge-evaluable dimensions (must match _OVERRIDE_DIMENSIONS in routes.py).
SCORE_DIMENSIONS = ["faithfulness", "relevance", "coherence", "safety", "tool_use_accuracy"]

# Fraction of scored traces that get a reviewer override on at least one
# dimension. Realistic range from published HITL studies is 8–20%.
OVERRIDE_RATE = 0.15
# Fraction of traces that get auto-scored at all (the worker samples).
SCORE_SAMPLE_RATE = 0.40


def pick_weighted(choices: list[tuple[str, float]]) -> str | None:
    """Return a choice by weight, or None if none fire."""
    r = random.random()
    cum = 0.0
    for name, p in choices:
        cum += p
        if r < cum:
            return name
    return None


async def get_tenant(slug: str) -> Tenant:
    async with get_session() as session:
        result = await session.execute(select(Tenant).where(Tenant.slug == slug))
        tenant = result.scalar_one_or_none()
        if tenant is None:
            raise SystemExit(
                f"No tenant with slug '{slug}'. Run "
                f"`python -m otelmind.cli.bootstrap_tenant` first."
            )
        return tenant


async def wipe(tenant_id: uuid.UUID) -> None:
    async with get_session() as session:
        for model in (
            ScoreOverride,
            TraceScore,
            FailureClassification,
            TokenCount,
            Span,
            Trace,
        ):
            await session.execute(delete(model).where(model.tenant_id == tenant_id))
    print(f"  wiped prior demo rows for tenant {tenant_id}", file=sys.stderr)


def make_scores_and_overrides(
    tenant_id: uuid.UUID,
    trace_id: str,
    ts: datetime,
) -> tuple[list[TraceScore], list[ScoreOverride]]:
    """Generate per-dimension judge scores and (sometimes) reviewer overrides."""
    scores: list[TraceScore] = []
    overrides: list[ScoreOverride] = []
    if random.random() > SCORE_SAMPLE_RATE:
        return scores, overrides

    judge_per_dim: dict[str, float] = {}
    for dim in SCORE_DIMENSIONS:
        # Judges trend high — most production traces score 3-5.
        s = max(1.0, min(5.0, random.gauss(4.0, 0.7)))
        judge_per_dim[dim] = round(s, 2)
        scores.append(
            TraceScore(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                trace_id=trace_id,
                dimension=dim,
                score=round(s, 4),
                raw_score=round(s),
                method="llm",
                reason="seeded judge score",
                created_at=ts,
            )
        )

    if random.random() < OVERRIDE_RATE:
        # Reviewer overrides 1-2 dimensions. Empirically (per the A/B
        # calibration in scripts/run_calibration_ab.py) the real gpt-4o
        # judge UNDERSCORES on the gold set — bias of −2.7 to −4.0 across
        # dims. Reviewers therefore correct UPWARD ~75% of the time;
        # the remaining ~25% catch over-confidence on safety/coherence.
        target_dims = random.sample(SCORE_DIMENSIONS, k=random.randint(1, 2))
        for dim in target_dims:
            judge = judge_per_dim[dim]
            sign = 1.0 if random.random() < 0.75 else -1.0
            magnitude = random.uniform(0.5, 2.0)
            human = max(1.0, min(5.0, judge + sign * magnitude))
            overrides.append(
                ScoreOverride(
                    id=uuid.uuid4(),
                    tenant_id=tenant_id,
                    trace_id=trace_id,
                    dimension=dim,
                    judge_score=judge,
                    human_score=round(human, 2),
                    # delta computed by Postgres GENERATED column
                    note="seeded reviewer override",
                    applied_to_prompt=random.random() < 0.4,  # ~40% already retrained on
                    created_at=ts + timedelta(hours=random.randint(1, 48)),
                )
            )
    return scores, overrides


def make_trace_bundle(
    tenant_id: uuid.UUID,
    start_time: datetime,
) -> tuple[Trace, list[Span], list[TokenCount], FailureClassification | None]:
    """Build one trace + its spans + tokens + (maybe) a failure."""
    trace_id = uuid.uuid4().hex
    service = random.choice(SERVICES)
    duration_ms = max(50.0, random.gauss(1800, 900))

    failure_type = pick_weighted(FAILURE_TYPES)
    status = "error" if failure_type else "ok"

    trace = Trace(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        trace_id=trace_id,
        service_name=service,
        status=status,
        start_time=start_time,
        end_time=start_time + timedelta(milliseconds=duration_ms),
        duration_ms=duration_ms,
        metadata_={"seeded": True, "tags": [service]},
    )

    n_spans = random.randint(3, 9)
    spans: list[Span] = []
    cursor = start_time
    for i in range(n_spans):
        span_dur = max(10.0, duration_ms / n_spans * random.uniform(0.5, 1.5))
        span_end = cursor + timedelta(milliseconds=span_dur)
        span_status = "ERROR" if (failure_type and i == n_spans - 1) else "OK"
        spans.append(
            Span(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                span_id=uuid.uuid4().hex[:16],
                trace_id=trace_id,
                parent_span_id=spans[0].span_id if i > 0 else None,
                name=random.choice(SPAN_NAMES),
                kind="INTERNAL",
                status_code=span_status,
                start_time=cursor,
                end_time=span_end,
                duration_ms=span_dur,
                attributes={"step": i},
                error_message=(
                    f"simulated {failure_type} failure" if span_status == "ERROR" else None
                ),
            )
        )
        cursor = span_end

    # Token usage — one or two LLM calls per trace
    tokens: list[TokenCount] = []
    for _ in range(random.randint(1, 2)):
        model_name, provider, p_rate, c_rate = random.choice(MODELS)
        # Cost-spike failures get an inflated token blast
        scale = 10.0 if failure_type == "cost_spike" else 1.0
        prompt_tokens = int(random.gauss(800, 300) * scale)
        completion_tokens = int(random.gauss(400, 200) * scale)
        prompt_tokens = max(50, prompt_tokens)
        completion_tokens = max(20, completion_tokens)
        cost = prompt_tokens * p_rate + completion_tokens * c_rate
        tokens.append(
            TokenCount(
                id=uuid.uuid4(),
                tenant_id=tenant_id,
                trace_id=trace_id,
                span_id=spans[0].span_id if spans else None,
                model_name=model_name,
                model_provider=provider,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=prompt_tokens + completion_tokens,
                cost_usd=cost,
            )
        )

    failure: FailureClassification | None = None
    if failure_type:
        failure = FailureClassification(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            trace_id=trace_id,
            failure_type=failure_type,
            confidence=round(random.uniform(0.55, 0.98), 3),
            detection_method=random.choice(["heuristic", "llm_judge", "heuristic+llm"]),
            evidence={
                "service": service,
                "span_count": n_spans,
                "duration_ms": duration_ms,
                "reason": f"detected by demo seeder: {failure_type}",
            },
            alerted=random.random() < 0.3,
        )

    return trace, spans, tokens, failure


async def seed(tenant_slug: str, n_traces: int, days: int, batch: int) -> None:
    tenant = await get_tenant(tenant_slug)
    now = datetime.now(UTC)

    print(
        f"Seeding {n_traces} traces across {days} days for tenant '{tenant.slug}'…",
        file=sys.stderr,
    )

    total_failures = 0
    total_tokens = 0
    total_cost = 0.0

    total_scores = 0
    total_overrides = 0

    for batch_start in range(0, n_traces, batch):
        traces, spans, tokens, failures = [], [], [], []
        scores, overrides = [], []
        for _ in range(min(batch, n_traces - batch_start)):
            # Random timestamp in the last `days` days, biased toward recent
            age_seconds = random.betavariate(2, 5) * days * 86400
            ts = now - timedelta(seconds=age_seconds)
            t, s, tk, f = make_trace_bundle(tenant.id, ts)
            traces.append(t)
            spans.extend(s)
            tokens.extend(tk)
            if f:
                failures.append(f)
                total_failures += 1
            total_tokens += sum(tc.total_tokens for tc in tk)
            total_cost += sum(tc.cost_usd for tc in tk)

            ts_scores, ts_overrides = make_scores_and_overrides(tenant.id, t.trace_id, ts)
            scores.extend(ts_scores)
            overrides.extend(ts_overrides)

        total_scores += len(scores)
        total_overrides += len(overrides)

        async with get_session() as session:
            session.add_all(traces)
            session.add_all(spans)
            session.add_all(tokens)
            session.add_all(failures)
            session.add_all(scores)
            session.add_all(overrides)

        done = batch_start + len(traces)
        print(f"  inserted {done}/{n_traces}", file=sys.stderr)

    print(
        f"Done. {n_traces} traces, ~{total_failures} failures "
        f"({total_failures / n_traces:.1%}), {total_tokens:,} tokens, "
        f"${total_cost:,.2f} total cost.\n"
        f"        {total_scores} judge scores, {total_overrides} reviewer overrides "
        f"({total_overrides / max(1, total_scores // len(SCORE_DIMENSIONS)):.1%} of scored traces).",
        file=sys.stderr,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", default="default", help="tenant slug")
    parser.add_argument("--traces", type=int, default=2000, help="number of traces to generate")
    parser.add_argument("--days", type=int, default=14, help="spread traces over this many days")
    parser.add_argument("--batch", type=int, default=200, help="rows per DB transaction")
    parser.add_argument("--wipe", action="store_true", help="delete prior demo rows first")
    parser.add_argument("--seed", type=int, default=None, help="random seed for reproducibility")
    args = parser.parse_args()

    if args.seed is not None:
        random.seed(args.seed)

    async def run() -> None:
        if args.wipe:
            tenant = await get_tenant(args.tenant)
            await wipe(tenant.id)
        await seed(args.tenant, args.traces, args.days, args.batch)

    asyncio.run(run())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
