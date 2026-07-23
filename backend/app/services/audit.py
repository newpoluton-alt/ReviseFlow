from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditEvent, utcnow


def event_proposal_ids(event: AuditEvent) -> list[str]:
    """Return proposal IDs affected by a decision event in their recorded order."""

    transitions = event.payload.get("transitions", [])
    ids = [
        str(transition["proposal_id"])
        for transition in transitions
        if isinstance(transition, dict) and transition.get("proposal_id")
    ]
    if ids:
        return list(dict.fromkeys(ids))
    values = event.payload.get("proposal_ids", [])
    if not isinstance(values, list):
        return []
    return list(dict.fromkeys(str(value) for value in values))


def current_acceptance_owners(events: list[AuditEvent]) -> dict[str, uuid.UUID]:
    """Replay decisions and map each currently accepted proposal to its accept event."""

    owners: dict[str, uuid.UUID] = {}
    for event in sorted(events, key=lambda value: value.sequence):
        if event.event_type == "proposals_accepted":
            for proposal_id in event_proposal_ids(event):
                owners[proposal_id] = event.id
        elif event.event_type in {"proposals_rejected", "proposals_rolled_back"}:
            for proposal_id in event_proposal_ids(event):
                owners.pop(proposal_id, None)
    return owners


def _timestamp(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    else:
        value = value.astimezone(UTC)
    return value.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _event_hash(
    *,
    event_id: uuid.UUID,
    dataset_id: uuid.UUID,
    sequence: int,
    event_type: str,
    actor: str,
    entity_type: str,
    entity_id: str,
    payload: dict[str, Any],
    previous_hash: str | None,
    created_at: datetime,
) -> str:
    canonical = json.dumps(
        {
            "id": str(event_id),
            "dataset_id": str(dataset_id),
            "sequence": sequence,
            "event_type": event_type,
            "actor": actor,
            "entity_type": entity_type,
            "entity_id": entity_id,
            "payload": payload,
            "previous_hash": previous_hash,
            "created_at": _timestamp(created_at),
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def append_event(
    session: Session,
    *,
    dataset_id: uuid.UUID,
    event_type: str,
    actor: str,
    entity_type: str,
    entity_id: str,
    payload: dict[str, Any],
) -> AuditEvent:
    previous = session.scalar(
        select(AuditEvent)
        .where(AuditEvent.dataset_id == dataset_id)
        .order_by(AuditEvent.sequence.desc())
        .limit(1)
    )
    sequence = 1 if previous is None else previous.sequence + 1
    previous_hash = None if previous is None else previous.event_hash
    event_id = uuid.uuid4()
    created_at = utcnow()
    event = AuditEvent(
        id=event_id,
        dataset_id=dataset_id,
        sequence=sequence,
        event_type=event_type,
        actor=actor,
        entity_type=entity_type,
        entity_id=entity_id,
        payload=payload,
        previous_hash=previous_hash,
        event_hash=_event_hash(
            event_id=event_id,
            dataset_id=dataset_id,
            sequence=sequence,
            event_type=event_type,
            actor=actor,
            entity_type=entity_type,
            entity_id=entity_id,
            payload=payload,
            previous_hash=previous_hash,
            created_at=created_at,
        ),
        created_at=created_at,
    )
    session.add(event)
    session.flush()
    return event


def verify_chain(session: Session, dataset_id: uuid.UUID) -> tuple[bool, int, str | None]:
    events = session.scalars(
        select(AuditEvent)
        .where(AuditEvent.dataset_id == dataset_id)
        .order_by(AuditEvent.sequence)
    ).all()
    previous_hash: str | None = None
    expected_sequence = 1
    for event in events:
        if event.sequence != expected_sequence or event.previous_hash != previous_hash:
            return False, len(events), str(event.id)
        expected_hash = _event_hash(
            event_id=event.id,
            dataset_id=event.dataset_id,
            sequence=event.sequence,
            event_type=event.event_type,
            actor=event.actor,
            entity_type=event.entity_type,
            entity_id=event.entity_id,
            payload=event.payload,
            previous_hash=event.previous_hash,
            created_at=event.created_at,
        )
        if event.event_hash != expected_hash:
            return False, len(events), str(event.id)
        previous_hash = event.event_hash
        expected_sequence += 1
    return True, len(events), None
