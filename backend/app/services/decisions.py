from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.exceptions import ConflictError, NotFoundError, ServiceError
from app.models import CorrectionProposal, utcnow
from app.services.audit import append_event
from app.services.datasets import get_dataset


@dataclass(frozen=True)
class DecisionResult:
    changed: list[CorrectionProposal]
    skipped_ids: list[uuid.UUID]


def decide(
    session: Session,
    dataset_id: uuid.UUID,
    *,
    decision: str,
    actor: str,
    proposal_ids: list[uuid.UUID] | None = None,
    group_key: str | None = None,
    strict_single: bool = False,
    note: str | None = None,
) -> DecisionResult:
    if decision not in {"accept", "reject"}:
        raise ServiceError("Decision must be accept or reject")
    dataset = get_dataset(session, dataset_id, for_update=True)
    proposals = _select_proposals(
        session,
        dataset_id,
        proposal_ids=proposal_ids,
        group_key=group_key,
        accepted_only=False,
    )

    target_state = "accepted" if decision == "accept" else "rejected"
    changed: list[CorrectionProposal] = []
    skipped: list[uuid.UUID] = []
    transitions: list[dict[str, str]] = []
    now = utcnow()
    for proposal in proposals:
        if proposal.state == target_state:
            skipped.append(proposal.id)
            continue
        if decision == "reject" and proposal.state == "accepted":
            if strict_single:
                raise ConflictError("Rollback an accepted proposal before rejecting it")
            skipped.append(proposal.id)
            continue
        previous_state = proposal.state
        proposal.state = target_state
        proposal.decided_at = now
        proposal.decided_by = actor
        proposal.rolled_back_at = None
        changed.append(proposal)
        transitions.append(
            {"proposal_id": str(proposal.id), "from": previous_state, "to": target_state}
        )

    if changed:
        dataset.status = (
            "changed" if _will_have_accepted(session, dataset_id, changed) else "review"
        )
        session.flush()
        payload: dict[str, object] = {
            "transitions": transitions,
            "group_key": group_key,
            "changed_count": len(changed),
        }
        if note is not None:
            payload["note"] = note
        append_event(
            session,
            dataset_id=dataset.id,
            event_type=f"proposals_{target_state}",
            actor=actor,
            entity_type="proposal_group" if group_key else "proposal",
            entity_id=group_key or (str(changed[0].id) if len(changed) == 1 else "selection"),
            payload=payload,
        )
        session.commit()
    return DecisionResult(changed=changed, skipped_ids=skipped)


def rollback(
    session: Session,
    dataset_id: uuid.UUID,
    *,
    actor: str,
    proposal_ids: list[uuid.UUID] | None = None,
    group_key: str | None = None,
    all_accepted: bool = False,
    strict_single: bool = False,
) -> DecisionResult:
    dataset = get_dataset(session, dataset_id, for_update=True)
    if all_accepted:
        proposals = list(
            session.scalars(
                select(CorrectionProposal)
                .where(
                    CorrectionProposal.dataset_id == dataset_id,
                    CorrectionProposal.state == "accepted",
                )
                .order_by(CorrectionProposal.row_index, CorrectionProposal.column_name)
            ).all()
        )
    else:
        proposals = _select_proposals(
            session,
            dataset_id,
            proposal_ids=proposal_ids,
            group_key=group_key,
            accepted_only=False,
        )

    changed: list[CorrectionProposal] = []
    skipped: list[uuid.UUID] = []
    transitions: list[dict[str, str]] = []
    now = utcnow()
    for proposal in proposals:
        if proposal.state != "accepted":
            if strict_single:
                raise ConflictError("Only accepted proposals can be rolled back")
            skipped.append(proposal.id)
            continue
        proposal.state = "rolled_back"
        proposal.rolled_back_at = now
        changed.append(proposal)
        transitions.append(
            {"proposal_id": str(proposal.id), "from": "accepted", "to": "rolled_back"}
        )

    if changed:
        session.flush()
        remaining_accepted = session.scalar(
            select(CorrectionProposal.id)
            .where(
                CorrectionProposal.dataset_id == dataset_id,
                CorrectionProposal.state == "accepted",
            )
            .limit(1)
        )
        dataset.status = "changed" if remaining_accepted is not None else "review"
        append_event(
            session,
            dataset_id=dataset.id,
            event_type="proposals_rolled_back",
            actor=actor,
            entity_type="proposal_group" if group_key or all_accepted else "proposal",
            entity_id=group_key or ("all" if all_accepted else str(changed[0].id)),
            payload={
                "transitions": transitions,
                "proposal_ids": [str(proposal.id) for proposal in changed],
                "group_key": group_key,
                "changed_count": len(changed),
            },
        )
        session.commit()
    return DecisionResult(changed=changed, skipped_ids=skipped)


def _select_proposals(
    session: Session,
    dataset_id: uuid.UUID,
    *,
    proposal_ids: list[uuid.UUID] | None,
    group_key: str | None,
    accepted_only: bool,
) -> list[CorrectionProposal]:
    if bool(proposal_ids) == bool(group_key):
        raise ServiceError("Provide exactly one of proposal_ids or group_key")

    statement = select(CorrectionProposal).where(CorrectionProposal.dataset_id == dataset_id)
    if proposal_ids:
        unique_ids = list(dict.fromkeys(proposal_ids))
        statement = statement.where(CorrectionProposal.id.in_(unique_ids))
    else:
        statement = statement.where(CorrectionProposal.group_key == group_key)
    if accepted_only:
        statement = statement.where(CorrectionProposal.state == "accepted")
    statement = statement.order_by(CorrectionProposal.row_index, CorrectionProposal.column_name)
    proposals = list(session.scalars(statement).all())

    if proposal_ids and len(proposals) != len(set(proposal_ids)):
        raise NotFoundError("One or more proposals were not found in this dataset")
    if group_key and not proposals:
        raise NotFoundError("Proposal group not found")
    return proposals


def _will_have_accepted(
    session: Session,
    dataset_id: uuid.UUID,
    changed: list[CorrectionProposal],
) -> bool:
    if any(proposal.state == "accepted" for proposal in changed):
        return True
    changed_ids = [proposal.id for proposal in changed]
    return (
        session.scalar(
            select(CorrectionProposal.id)
            .where(
                CorrectionProposal.dataset_id == dataset_id,
                CorrectionProposal.state == "accepted",
                CorrectionProposal.id.not_in(changed_ids),
            )
            .limit(1)
        )
        is not None
    )
