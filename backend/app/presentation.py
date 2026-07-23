from __future__ import annotations

import uuid
from collections import Counter

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuditEvent, CorrectionProposal, Dataset
from app.schemas import (
    CellChange,
    ColumnMeta,
    DataRow,
    DatasetSummary,
    FrontendAuditEvent,
    ReviewWorkspace,
)
from app.services.audit import current_acceptance_owners, event_proposal_ids
from app.services.datasets import current_table, get_proposals
from app.storage import ObjectStorage


def dataset_summary(session: Session, dataset: Dataset) -> DatasetSummary:
    proposals = get_proposals(session, dataset.id)
    counts = Counter(proposal.state for proposal in proposals)
    issue_rows = {proposal.row_index for proposal in proposals}
    latest_event = session.scalar(
        select(AuditEvent)
        .where(AuditEvent.dataset_id == dataset.id)
        .order_by(AuditEvent.sequence.desc())
        .limit(1)
    )
    upload_event = session.scalar(
        select(AuditEvent)
        .where(
            AuditEvent.dataset_id == dataset.id,
            AuditEvent.event_type == "dataset_uploaded",
        )
        .order_by(AuditEvent.sequence)
        .limit(1)
    )
    if dataset.status == "uploaded":
        status = "validating"
    elif not proposals:
        status = "clean"
    else:
        status = "ready"
    return DatasetSummary(
        id=str(dataset.id),
        name=dataset.original_filename,
        fileType="CSV" if dataset.file_format == "csv" else "XLSX",
        status=status,
        rows=dataset.row_count,
        columns=dataset.column_count,
        sizeBytes=dataset.size_bytes,
        uploadedAt=dataset.created_at.isoformat(),
        uploadedBy=upload_event.actor if upload_event is not None else "unknown",
        cleanRows=max(dataset.row_count - len(issue_rows), 0),
        issueCount=len(proposals),
        acceptedChanges=counts["accepted"],
        pendingChanges=counts["pending"] + counts["rolled_back"],
        version=latest_event.sequence if latest_event is not None else 0,
    )


def review_workspace(
    session: Session,
    storage: ObjectStorage,
    dataset: Dataset,
    *,
    row_limit: int = 500,
) -> ReviewWorkspace:
    proposals = get_proposals(session, dataset.id)
    table = current_table(session, storage, dataset)
    audit_events = session.scalars(
        select(AuditEvent)
        .where(AuditEvent.dataset_id == dataset.id)
        .order_by(AuditEvent.sequence.desc())
    ).all()
    acceptance_owners = current_acceptance_owners(list(audit_events))
    accepted_ids = {
        str(proposal.id) for proposal in proposals if proposal.state == "accepted"
    }
    context_end = min(row_limit, len(table.rows))
    visible_row_indexes = set(range(context_end))
    visible_row_indexes.update(
        proposal.row_index
        for proposal in proposals
        if 0 <= proposal.row_index < len(table.rows)
    )
    return ReviewWorkspace(
        dataset=dataset_summary(session, dataset),
        columns=[_column_meta(column, proposals) for column in table.columns],
        rows=[
            DataRow(id=f"row-{index}", index=index, values=table.rows[index])
            for index in sorted(visible_row_indexes)
        ],
        changes=[_cell_change(proposal) for proposal in proposals],
        audit=[
            _frontend_audit(event, accepted_ids, acceptance_owners) for event in audit_events
        ],
    )


def latest_version(session: Session, dataset_id: uuid.UUID) -> int:
    return (
        session.scalar(
            select(func.max(AuditEvent.sequence)).where(AuditEvent.dataset_id == dataset_id)
        )
        or 0
    )


def _column_meta(column: str, proposals: list[CorrectionProposal]) -> ColumnMeta:
    lowered = column.lower()
    issue_types = {
        proposal.issue_type for proposal in proposals if proposal.column_name == column
    }
    if "email" in lowered or "email_normalization" in issue_types:
        kind = "email"
    elif "date" in lowered or issue_types & {"date_normalization", "invalid_date"}:
        kind = "date"
    elif any(token in lowered for token in ("price", "amount", "cost", "total", "balance")):
        kind = "currency"
    elif issue_types & {"numeric_coercion", "range_violation", "outlier"}:
        kind = "number"
    else:
        kind = "string"
    return ColumnMeta(key=column, label=column.replace("_", " ").strip().title(), type=kind)


def _cell_change(proposal: CorrectionProposal) -> CellChange:
    severity = {"error": "critical", "warning": "warning"}.get(proposal.severity, "info")
    if proposal.issue_type == "blank_normalization":
        category = "missing"
    elif proposal.issue_type in {"range_violation", "outlier"}:
        category = "range"
    elif proposal.issue_type in {
        "email_normalization",
        "boolean_normalization",
        "trim_whitespace",
    }:
        category = "standardization"
    else:
        category = "format"
    status = "pending" if proposal.state == "rolled_back" else proposal.state
    return CellChange(
        id=str(proposal.id),
        rowId=f"row-{proposal.row_index}",
        rowIndex=proposal.row_index,
        column=proposal.column_name,
        original=proposal.original_value,
        proposed=proposal.proposed_value,
        confidence=proposal.confidence,
        rule=proposal.issue_type,
        severity=severity,
        category=category,
        status=status,
        reason=proposal.message,
        groupId=proposal.group_key,
    )


def _frontend_audit(
    event: AuditEvent,
    accepted_ids: set[str],
    acceptance_owners: dict[str, uuid.UUID],
) -> FrontendAuditEvent:
    event_type = _event_type(event.event_type)
    change_ids = _change_ids(event)
    title = {
        "upload": "Original file uploaded",
        "validation": "Dataset validated",
        "proposal": "Corrections proposed",
        "accept": "Corrections accepted",
        "reject": "Corrections rejected",
        "rollback": "Changes rolled back",
        "export": "Revised CSV exported",
    }[event_type]
    return FrontendAuditEvent(
        id=str(event.id),
        type=event_type,
        title=title,
        description=_event_description(event, title),
        actor=event.actor,
        createdAt=event.created_at.isoformat(),
        version=event.sequence,
        reversible=event_type == "accept"
        and any(
            change_id in accepted_ids and acceptance_owners.get(change_id) == event.id
            for change_id in change_ids
        ),
        changeIds=change_ids or None,
    )


def _event_type(value: str) -> str:
    if value == "dataset_uploaded":
        return "upload"
    if value == "dataset_analyzed":
        return "validation"
    if value == "proposals_accepted":
        return "accept"
    if value == "proposals_rejected":
        return "reject"
    if value == "proposals_rolled_back":
        return "rollback"
    if value == "dataset_exported":
        return "export"
    return "proposal"


def _change_ids(event: AuditEvent) -> list[str]:
    return event_proposal_ids(event)


def _event_description(event: AuditEvent, fallback: str) -> str:
    count = event.payload.get("changed_count") or event.payload.get("proposal_count")
    if isinstance(count, int):
        return f"{fallback}: {count} cell change{'s' if count != 1 else ''}"
    filename = event.payload.get("filename")
    if filename:
        return f"{fallback}: {filename}"
    return fallback
