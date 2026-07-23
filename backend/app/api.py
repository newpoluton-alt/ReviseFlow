from __future__ import annotations

import re
import uuid
from collections import Counter
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Actor, get_actor
from app.database import get_session
from app.exceptions import ConflictError, NotFoundError
from app.models import AuditEvent
from app.presentation import dataset_summary, latest_version, review_workspace
from app.schemas import (
    AnalysisResult,
    AuditEventRead,
    AuditVerification,
    DatasetListResponse,
    DatasetRead,
    DecisionRequest,
    DecisionResultRead,
    FrontendDecisionRequest,
    FrontendDecisionResponse,
    FrontendRollbackRequest,
    GroupDecisionRequest,
    GroupRollbackRequest,
    ProposalRead,
    ReviewWorkspace,
    UploadResponse,
)
from app.services.audit import (
    append_event,
    current_acceptance_owners,
    event_proposal_ids,
    verify_chain,
)
from app.services.datasets import (
    accepted_state_identity,
    analyze_dataset,
    create_dataset,
    current_table,
    get_dataset,
    get_proposals,
    group_counts,
    list_datasets,
    load_original_bytes,
)
from app.services.decisions import decide, rollback
from app.services.files import table_to_csv
from app.storage import ObjectStorage

router = APIRouter()
SessionDependency = Annotated[Session, Depends(get_session)]
ActorDependency = Annotated[Actor, Depends(get_actor)]


def get_storage(request: Request) -> ObjectStorage:
    return request.app.state.storage


StorageDependency = Annotated[ObjectStorage, Depends(get_storage)]


@router.get("/datasets", response_model=DatasetListResponse)
def datasets_index(
    session: SessionDependency,
    _: ActorDependency,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
) -> DatasetListResponse:
    items = [
        dataset_summary(session, dataset)
        for dataset in list_datasets(session, offset=offset, limit=limit)
    ]
    return DatasetListResponse(items=items)


@router.post("/datasets", response_model=UploadResponse, status_code=201)
async def datasets_upload(
    request: Request,
    session: SessionDependency,
    storage: StorageDependency,
    actor: ActorDependency,
    file: Annotated[UploadFile, File()],
) -> UploadResponse:
    max_bytes = request.app.state.settings.max_upload_bytes
    content = await file.read(max_bytes + 1)
    if len(content) > max_bytes:
        from app.exceptions import ServiceError

        raise ServiceError(
            f"Upload exceeds the {max_bytes}-byte limit",
            status_code=413,
            code="upload_too_large",
        )
    if not content:
        from app.exceptions import ServiceError

        raise ServiceError("The uploaded file is empty")
    dataset = create_dataset(
        session,
        storage,
        filename=file.filename or "upload.csv",
        content_type=file.content_type or "application/octet-stream",
        content=content,
        actor=actor.subject,
    )
    analyze_dataset(session, storage, dataset.id, actor=actor.subject)
    dataset = get_dataset(session, dataset.id)
    return UploadResponse(dataset=dataset_summary(session, dataset))


@router.post(
    "/datasets/upload",
    response_model=UploadResponse,
    status_code=201,
    include_in_schema=False,
)
async def datasets_upload_alias(
    request: Request,
    session: SessionDependency,
    storage: StorageDependency,
    actor: ActorDependency,
    file: Annotated[UploadFile, File()],
) -> UploadResponse:
    return await datasets_upload(request, session, storage, actor, file)


@router.get("/datasets/{dataset_id}", response_model=DatasetRead)
def dataset_detail(
    dataset_id: uuid.UUID,
    session: SessionDependency,
    _: ActorDependency,
) -> DatasetRead:
    return DatasetRead.model_validate(get_dataset(session, dataset_id))


@router.post("/datasets/{dataset_id}/analyze", response_model=AnalysisResult)
def dataset_analyze(
    dataset_id: uuid.UUID,
    session: SessionDependency,
    storage: StorageDependency,
    actor: ActorDependency,
) -> AnalysisResult:
    proposals = analyze_dataset(session, storage, dataset_id, actor=actor.subject)
    counts = Counter(proposal.issue_type for proposal in proposals)
    return AnalysisResult(
        dataset_id=dataset_id,
        proposal_count=len(proposals),
        issue_counts=dict(sorted(counts.items())),
        groups=group_counts(proposals),
    )


@router.get("/datasets/{dataset_id}/review", response_model=ReviewWorkspace)
def dataset_review(
    dataset_id: uuid.UUID,
    session: SessionDependency,
    storage: StorageDependency,
    actor: ActorDependency,
) -> ReviewWorkspace:
    dataset = get_dataset(session, dataset_id)
    if dataset.analyzed_at is None:
        analyze_dataset(session, storage, dataset_id, actor=actor.subject)
        dataset = get_dataset(session, dataset_id)
    return review_workspace(session, storage, dataset)


@router.get("/datasets/{dataset_id}/proposals", response_model=list[ProposalRead])
def proposals_index(
    dataset_id: uuid.UUID,
    session: SessionDependency,
    _: ActorDependency,
    state: str | None = Query(default=None, pattern="^(pending|accepted|rejected|rolled_back)$"),
) -> list[ProposalRead]:
    get_dataset(session, dataset_id)
    return [
        ProposalRead.model_validate(value)
        for value in get_proposals(session, dataset_id, state=state)
    ]


@router.post(
    "/datasets/{dataset_id}/proposals/{proposal_id}/decision",
    response_model=DecisionResultRead,
)
def proposal_decision(
    dataset_id: uuid.UUID,
    proposal_id: uuid.UUID,
    body: DecisionRequest,
    session: SessionDependency,
    actor: ActorDependency,
) -> DecisionResultRead:
    result = decide(
        session,
        dataset_id,
        decision=body.decision,
        actor=actor.subject,
        proposal_ids=[proposal_id],
        strict_single=True,
    )
    return DecisionResultRead(
        changed=[ProposalRead.model_validate(value) for value in result.changed],
        skipped_ids=result.skipped_ids,
    )


@router.post(
    "/datasets/{dataset_id}/proposals/{proposal_id}/rollback",
    response_model=DecisionResultRead,
)
def proposal_rollback(
    dataset_id: uuid.UUID,
    proposal_id: uuid.UUID,
    session: SessionDependency,
    actor: ActorDependency,
) -> DecisionResultRead:
    result = rollback(
        session,
        dataset_id,
        actor=actor.subject,
        proposal_ids=[proposal_id],
        strict_single=True,
    )
    return DecisionResultRead(
        changed=[ProposalRead.model_validate(value) for value in result.changed],
        skipped_ids=result.skipped_ids,
    )


@router.post("/datasets/{dataset_id}/proposal-groups/decision", response_model=DecisionResultRead)
def proposal_group_decision(
    dataset_id: uuid.UUID,
    body: GroupDecisionRequest,
    session: SessionDependency,
    actor: ActorDependency,
) -> DecisionResultRead:
    result = decide(
        session,
        dataset_id,
        decision=body.decision,
        actor=actor.subject,
        group_key=body.group_key,
    )
    return DecisionResultRead(
        changed=[ProposalRead.model_validate(value) for value in result.changed],
        skipped_ids=result.skipped_ids,
    )


@router.post("/datasets/{dataset_id}/proposal-groups/rollback", response_model=DecisionResultRead)
def proposal_group_rollback(
    dataset_id: uuid.UUID,
    body: GroupRollbackRequest,
    session: SessionDependency,
    actor: ActorDependency,
) -> DecisionResultRead:
    result = rollback(
        session,
        dataset_id,
        actor=actor.subject,
        group_key=body.group_key,
    )
    return DecisionResultRead(
        changed=[ProposalRead.model_validate(value) for value in result.changed],
        skipped_ids=result.skipped_ids,
    )


@router.post(
    "/datasets/{dataset_id}/changes/{decision_name}",
    response_model=FrontendDecisionResponse,
)
def frontend_decision(
    dataset_id: uuid.UUID,
    decision_name: str,
    body: FrontendDecisionRequest,
    session: SessionDependency,
    actor: ActorDependency,
) -> FrontendDecisionResponse:
    if decision_name not in {"accept", "reject"}:
        raise NotFoundError("Decision endpoint not found")
    result = decide(
        session,
        dataset_id,
        decision=decision_name,
        actor=actor.subject,
        proposal_ids=body.changeIds,
        note=body.note,
    )
    return FrontendDecisionResponse(
        datasetId=str(dataset_id),
        decision="accepted" if decision_name == "accept" else "rejected",
        appliedChangeIds=[str(proposal.id) for proposal in result.changed],
        version=latest_version(session, dataset_id),
    )


@router.post("/datasets/{dataset_id}/rollback", response_model=ReviewWorkspace)
def frontend_rollback(
    dataset_id: uuid.UUID,
    body: FrontendRollbackRequest,
    session: SessionDependency,
    storage: StorageDependency,
    actor: ActorDependency,
) -> ReviewWorkspace:
    # Serialize event-lineage checks with every other decision for this dataset.
    get_dataset(session, dataset_id, for_update=True)
    event = session.scalar(
        select(AuditEvent).where(
            AuditEvent.id == body.eventId,
            AuditEvent.dataset_id == dataset_id,
        )
    )
    if event is None:
        raise NotFoundError("Audit event not found")
    if event.event_type != "proposals_accepted":
        raise ConflictError("Only an acceptance event can be rolled back")
    events = list(
        session.scalars(
            select(AuditEvent)
            .where(AuditEvent.dataset_id == dataset_id)
            .order_by(AuditEvent.sequence)
        ).all()
    )
    owners = current_acceptance_owners(events)
    proposal_ids = [
        uuid.UUID(proposal_id)
        for proposal_id in event_proposal_ids(event)
        if owners.get(proposal_id) == event.id
    ]
    if not proposal_ids:
        raise ConflictError("The acceptance event has no reversible changes")
    result = rollback(session, dataset_id, actor=actor.subject, proposal_ids=proposal_ids)
    if not result.changed:
        raise ConflictError("This acceptance event has already been rolled back")
    return review_workspace(session, storage, get_dataset(session, dataset_id))


@router.get("/datasets/{dataset_id}/export")
def dataset_export(
    dataset_id: uuid.UUID,
    session: SessionDependency,
    storage: StorageDependency,
    actor: ActorDependency,
) -> Response:
    dataset = get_dataset(session, dataset_id, for_update=True)
    table = current_table(session, storage, dataset)
    content = table_to_csv(table)
    state_identity = accepted_state_identity(session, dataset.id)
    append_event(
        session,
        dataset_id=dataset.id,
        event_type="dataset_exported",
        actor=actor.subject,
        entity_type="dataset",
        entity_id=str(dataset.id),
        payload={
            "format": "csv",
            "row_count": len(table.rows),
            "accepted_change_count": len(get_proposals(session, dataset.id, state="accepted")),
            "source_sha256": dataset.original_sha256,
            "decision_state_sha256": state_identity,
        },
    )
    session.commit()
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", Path(dataset.original_filename).stem).strip("-")
    filename = f"{stem or 'dataset'}-revised.csv"
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": _attachment_header(filename),
            "X-ReviseFlow-Source-SHA256": dataset.original_sha256,
            "X-ReviseFlow-Decision-State": state_identity,
        },
    )


@router.get("/datasets/{dataset_id}/original")
def dataset_original(
    dataset_id: uuid.UUID,
    session: SessionDependency,
    storage: StorageDependency,
    _: ActorDependency,
) -> Response:
    dataset = get_dataset(session, dataset_id)
    return Response(
        content=load_original_bytes(dataset, storage),
        media_type=_canonical_media_type(dataset.file_format),
        headers={
            "Content-Disposition": _attachment_header(dataset.original_filename),
            "X-ReviseFlow-Source-SHA256": dataset.original_sha256,
        },
    )


@router.get("/datasets/{dataset_id}/audit-events", response_model=list[AuditEventRead])
def audit_index(
    dataset_id: uuid.UUID,
    session: SessionDependency,
    _: ActorDependency,
) -> list[AuditEventRead]:
    get_dataset(session, dataset_id)
    events = session.scalars(
        select(AuditEvent)
        .where(AuditEvent.dataset_id == dataset_id)
        .order_by(AuditEvent.sequence)
    ).all()
    return [AuditEventRead.model_validate(event) for event in events]


@router.get("/datasets/{dataset_id}/audit-events/verify", response_model=AuditVerification)
def audit_verify(
    dataset_id: uuid.UUID,
    session: SessionDependency,
    _: ActorDependency,
) -> AuditVerification:
    get_dataset(session, dataset_id)
    valid, count, invalid_id = verify_chain(session, dataset_id)
    return AuditVerification(
        dataset_id=dataset_id,
        valid=valid,
        event_count=count,
        invalid_event_id=invalid_id,
    )


def _canonical_media_type(file_format: str) -> str:
    if file_format == "csv":
        return "text/csv"
    return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _attachment_header(filename: str) -> str:
    leaf = Path(filename.replace("\\", "/")).name
    clean = "".join(
        character for character in leaf if ord(character) >= 32 and ord(character) != 127
    )
    clean = clean or "dataset"
    fallback = re.sub(r"[^A-Za-z0-9._-]+", "-", clean).strip("-") or "dataset"
    encoded = quote(clean, safe="")
    return f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{encoded}"
