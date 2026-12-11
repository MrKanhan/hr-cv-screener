"""HR actions -> training examples (Feedback rows). Routes call record_feedback(); the local trainer reads them."""
from __future__ import annotations

from ..settings_store import get as get_setting
from ...constants import (
    FB_FLAG_WRONG, FB_HIRE, FB_MISTAKE_MISSED, FB_REJECT, FB_SCORE_ADJUST, FB_SHORTLIST,
)
from ...extensions import db
from ...models import Candidate, Feedback

# Label implied by a decision when the HR did not give an explicit score.
_DECISION_TARGETS = {FB_SHORTLIST: 78.0, FB_HIRE: 92.0, FB_REJECT: 22.0}
FEEDBACK_WEIGHT = 3.0   # HR feedback counts 3x a synthetic example


def record_feedback(candidate: Candidate, fb_type: str, payload: dict | None = None,
                    user_id: int | None = None, commit: bool = True) -> Feedback:
    """Create a Feedback row with a snapshot of the job/CV/features so training survives deletions."""
    payload = dict(payload or {})
    target = None
    if fb_type in _DECISION_TARGETS:
        target = _DECISION_TARGETS[fb_type]
    elif fb_type == FB_SCORE_ADJUST:
        target = float(payload["score"])
    fb = Feedback(
        candidate_id=candidate.id,
        job_id=candidate.job_id,
        type=fb_type,
        payload=payload,
        features=candidate.features,
        job_snapshot=candidate.job.to_dict() if candidate.job else None,
        cv_text=candidate.raw_text,
        target_score=target,
        weight=FEEDBACK_WEIGHT,
        created_by=user_id,
    )
    db.session.add(fb)
    if commit:
        db.session.commit()
    _maybe_auto_retrain()
    return fb


def pending_count() -> int:
    return Feedback.query.filter(Feedback.used_in_version.is_(None),
                                 Feedback.type.notin_([FB_FLAG_WRONG, FB_MISTAKE_MISSED])).count()


def _maybe_auto_retrain() -> None:
    """Hook: the trainer module (Phase 2) provides maybe_auto_retrain(); until then this is a no-op."""
    if not get_setting("local_auto_retrain"):
        return
    try:
        from .trainer import maybe_auto_retrain  # type: ignore
    except ImportError:
        return
    maybe_auto_retrain()
