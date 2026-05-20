"""Convert unapplied reviewer overrides into judge few-shot examples.

This closes the HITL loop:

    judge scores → reviewer overrides them → feedback.harvest_overrides()
    bakes the corrections into the judge prompt as few-shot examples →
    next calibration run measures whether kappa moved.

The function is deliberately *pure* (returns example strings, doesn't
mutate global state) so it can be unit-tested without an LLM. The
endpoint in routes.py is the side-effectful caller that marks overrides
as applied once they've been baked into a deployed prompt.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select, update

from otelmind.db import get_session
from otelmind.storage.models import ScoreOverride


@dataclass
class FewShotExample:
    dimension: str
    judge_score: float
    human_score: float
    delta: float
    note: str | None

    def as_prompt_block(self) -> str:
        direction = "DOWN" if self.delta < 0 else "UP"
        return (
            f"- On dimension `{self.dimension}`, a previous reviewer corrected "
            f"the judge's score of {self.judge_score:.1f} {direction} to "
            f"{self.human_score:.1f} (Δ={self.delta:+.1f})."
            + (f" Reviewer note: {self.note}" if self.note else "")
        )


async def harvest_overrides(
    tenant_id,
    dimension: str | None = None,
    max_examples: int = 8,
    mark_applied: bool = False,
) -> list[FewShotExample]:
    """Return up to ``max_examples`` reviewer corrections worth folding into
    the judge prompt.

    Selection strategy: highest |delta| first — those are the corrections
    that most disagree with the judge, so they carry the most signal.
    Ties broken by recency. Optionally marks the returned rows as
    ``applied_to_prompt = True`` so they don't reappear next retrain.
    """
    async with get_session() as session:
        from sqlalchemy import desc, func

        stmt = (
            select(ScoreOverride)
            .where(
                ScoreOverride.tenant_id == tenant_id,
                ScoreOverride.applied_to_prompt.is_(False),
            )
            .order_by(desc(func.abs(ScoreOverride.delta)), desc(ScoreOverride.created_at))
            .limit(max_examples)
        )
        if dimension:
            stmt = stmt.where(ScoreOverride.dimension == dimension)

        rows = list((await session.execute(stmt)).scalars())

        if mark_applied and rows:
            await session.execute(
                update(ScoreOverride)
                .where(ScoreOverride.id.in_([r.id for r in rows]))
                .values(applied_to_prompt=True)
            )

    return [
        FewShotExample(
            dimension=r.dimension,
            judge_score=r.judge_score,
            human_score=r.human_score,
            delta=r.delta,
            note=r.note,
        )
        for r in rows
    ]


def build_prompt_addendum(examples: list[FewShotExample]) -> str:
    """Render the examples into a prompt fragment the judge can be primed with.

    The judge's existing per-dimension prompt is appended with this block
    so it sees past reviewer corrections before producing a new score —
    classic few-shot calibration.
    """
    if not examples:
        return ""
    lines = ["", "## Recent reviewer corrections (calibrate against these):"]
    lines.extend(ex.as_prompt_block() for ex in examples)
    lines.append("")
    return "\n".join(lines)
