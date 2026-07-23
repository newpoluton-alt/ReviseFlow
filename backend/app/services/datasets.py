from __future__ import annotations

import hashlib
import json
import logging
import uuid
from collections import Counter
from datetime import UTC
from pathlib import Path
from urllib.parse import unquote

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.exceptions import NotFoundError, ServiceError
from app.models import CorrectionProposal, Dataset, utcnow
from app.services.analysis import generate_corrections
from app.services.audit import append_event
from app.services.files import DataTable, detect_format, parse_table
from app.services.validation import validate_table_shape
from app.storage import ObjectStorage

logger = logging.getLogger(__name__)


def get_dataset(
    session: Session,
    dataset_id: uuid.UUID,
    *,
    for_update: bool = False,
) -> Dataset:
    statement = select(Dataset).where(Dataset.id == dataset_id)
    if for_update:
        statement = statement.with_for_update()
    dataset = session.scalar(statement)
    if dataset is None:
        raise NotFoundError("Dataset not found")
    return dataset


def list_datasets(session: Session, *, offset: int = 0, limit: int = 50) -> list[Dataset]:
    return list(
        session.scalars(
            select(Dataset).order_by(Dataset.created_at.desc()).offset(offset).limit(limit)
        ).all()
    )


def create_dataset(
    session: Session,
    storage: ObjectStorage,
    *,
    filename: str,
    content_type: str,
    content: bytes,
    actor: str,
) -> Dataset:
    file_format = detect_format(filename)
    table = parse_table(content, file_format)
    validate_table_shape(table)

    dataset_id = uuid.uuid4()
    extension = ".csv" if file_format == "csv" else ".xlsx"
    storage_key = f"datasets/{dataset_id}/original{extension}"
    dataset = Dataset(
        id=dataset_id,
        original_filename=_safe_original_filename(filename, extension),
        content_type=_safe_content_type(content_type, file_format),
        file_format=file_format,
        storage_key=storage_key,
        original_sha256=hashlib.sha256(content).hexdigest(),
        size_bytes=len(content),
        row_count=len(table.rows),
        column_count=len(table.columns),
        columns=table.columns,
        status="uploaded",
    )

    storage.put(storage_key, content, dataset.content_type)
    try:
        session.add(dataset)
        session.flush()
        append_event(
            session,
            dataset_id=dataset.id,
            event_type="dataset_uploaded",
            actor=actor,
            entity_type="dataset",
            entity_id=str(dataset.id),
            payload={
                "filename": dataset.original_filename,
                "file_format": dataset.file_format,
                "sha256": dataset.original_sha256,
                "size_bytes": dataset.size_bytes,
                "row_count": dataset.row_count,
                "column_count": dataset.column_count,
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        try:
            storage.delete(storage_key)
        except Exception:
            logger.warning(
                "Could not clean up original object after dataset transaction failure",
                extra={"storage_key": storage_key},
                exc_info=True,
            )
        raise
    return dataset


def analyze_dataset(
    session: Session,
    storage: ObjectStorage,
    dataset_id: uuid.UUID,
    *,
    actor: str,
) -> list[CorrectionProposal]:
    dataset = get_dataset(session, dataset_id, for_update=True)
    if dataset.analyzed_at is not None:
        return get_proposals(session, dataset_id)

    table = load_original_table(dataset, storage)
    validate_table_shape(table)
    suggestions = generate_corrections(table)
    proposals = [
        CorrectionProposal(
            id=uuid.uuid4(),
            dataset_id=dataset.id,
            row_index=suggestion.row_index,
            column_name=suggestion.column_name,
            group_key=suggestion.group_key,
            issue_type=suggestion.issue_type,
            severity=suggestion.severity,
            message=suggestion.message,
            original_value=suggestion.original_value,
            proposed_value=suggestion.proposed_value,
            confidence=suggestion.confidence,
            state="pending",
        )
        for suggestion in suggestions
    ]
    session.add_all(proposals)
    dataset.status = "review"
    dataset.analyzed_at = utcnow()
    session.flush()

    by_type = Counter(proposal.issue_type for proposal in proposals)
    append_event(
        session,
        dataset_id=dataset.id,
        event_type="dataset_analyzed",
        actor=actor,
        entity_type="dataset",
        entity_id=str(dataset.id),
        payload={
            "proposal_count": len(proposals),
            "issue_counts": dict(sorted(by_type.items())),
            "proposal_ids": [str(proposal.id) for proposal in proposals],
            "engine": "pandera+deterministic-rules-v1",
        },
    )
    session.commit()
    return proposals


def get_proposals(
    session: Session,
    dataset_id: uuid.UUID,
    *,
    state: str | None = None,
) -> list[CorrectionProposal]:
    statement = (
        select(CorrectionProposal)
        .where(CorrectionProposal.dataset_id == dataset_id)
        .order_by(CorrectionProposal.row_index, CorrectionProposal.column_name)
    )
    if state is not None:
        statement = statement.where(CorrectionProposal.state == state)
    return list(session.scalars(statement).all())


def load_original_bytes(dataset: Dataset, storage: ObjectStorage) -> bytes:
    try:
        content = storage.get(dataset.storage_key)
    except FileNotFoundError as exc:
        raise ServiceError(
            "The original object is unavailable",
            status_code=503,
            code="original_unavailable",
        ) from exc
    if hashlib.sha256(content).hexdigest() != dataset.original_sha256:
        raise ServiceError(
            "The original object failed its integrity check",
            status_code=500,
            code="original_integrity_failure",
        )
    return content


def load_original_table(dataset: Dataset, storage: ObjectStorage) -> DataTable:
    content = load_original_bytes(dataset, storage)
    return parse_table(content, dataset.file_format)


def current_table(session: Session, storage: ObjectStorage, dataset: Dataset) -> DataTable:
    original = load_original_table(dataset, storage)
    rows = [dict(row) for row in original.rows]
    accepted = session.scalars(
        select(CorrectionProposal)
        .where(
            CorrectionProposal.dataset_id == dataset.id,
            CorrectionProposal.state == "accepted",
        )
        .order_by(CorrectionProposal.row_index, CorrectionProposal.column_name)
    ).all()
    for proposal in accepted:
        if proposal.row_index >= len(rows) or proposal.column_name not in rows[proposal.row_index]:
            raise ServiceError(
                "An accepted proposal does not match the immutable original",
                status_code=500,
                code="proposal_integrity_failure",
            )
        source_value = rows[proposal.row_index][proposal.column_name]
        if not _cell_values_equal(source_value, proposal.original_value):
            raise ServiceError(
                "An accepted proposal's original value does not match the immutable source",
                status_code=500,
                code="proposal_integrity_failure",
            )
        rows[proposal.row_index][proposal.column_name] = proposal.proposed_value
    return DataTable(columns=original.columns, rows=rows)


def accepted_state_identity(session: Session, dataset_id: uuid.UUID) -> str:
    accepted = get_proposals(session, dataset_id, state="accepted")
    canonical = json.dumps(
        [
            {
                "proposal_id": str(proposal.id),
                "row_index": proposal.row_index,
                "column_name": proposal.column_name,
                "original_value": proposal.original_value,
                "proposed_value": proposal.proposed_value,
            }
            for proposal in accepted
        ],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def group_counts(proposals: list[CorrectionProposal]) -> list[dict[str, object]]:
    grouped: dict[str, Counter[str]] = {}
    for proposal in proposals:
        grouped.setdefault(proposal.group_key, Counter())[proposal.state] += 1
    return [
        {
            "group_key": group_key,
            "total": sum(states.values()),
            "pending": states["pending"],
            "accepted": states["accepted"],
            "rejected": states["rejected"],
            "rolled_back": states["rolled_back"],
        }
        for group_key, states in sorted(grouped.items())
    ]


def normalized_analyzed_at(dataset: Dataset) -> str | None:
    if dataset.analyzed_at is None:
        return None
    value = dataset.analyzed_at
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat()


def _default_content_type(file_format: str) -> str:
    if file_format == "csv":
        return "text/csv"
    return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _safe_original_filename(filename: str, extension: str) -> str:
    leaf = Path(unquote(filename).replace("\\", "/")).name
    clean = "".join(
        character for character in leaf if ord(character) >= 32 and ord(character) != 127
    )
    return clean[:255] or f"upload{extension}"


def _safe_content_type(content_type: str, file_format: str) -> str:
    normalized = content_type.partition(";")[0].strip().lower()
    allowed = (
        {"text/csv", "application/csv"}
        if file_format == "csv"
        else {"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
    )
    return normalized if normalized in allowed else _default_content_type(file_format)


def _cell_values_equal(left: object, right: object) -> bool:
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    return left == right
