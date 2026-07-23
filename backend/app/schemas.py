from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ApiModel(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)


class DatasetRead(ApiModel):
    id: uuid.UUID
    original_filename: str
    content_type: str
    file_format: str
    original_sha256: str
    size_bytes: int
    row_count: int
    column_count: int
    columns: list[str]
    status: str
    analyzed_at: datetime | None
    created_at: datetime


class ProposalRead(ApiModel):
    id: uuid.UUID
    dataset_id: uuid.UUID
    row_index: int
    column_name: str
    group_key: str
    issue_type: str
    severity: str
    message: str
    original_value: Any
    proposed_value: Any
    confidence: float
    state: str
    created_at: datetime
    decided_at: datetime | None
    decided_by: str | None
    rolled_back_at: datetime | None


class AuditEventRead(ApiModel):
    id: uuid.UUID
    dataset_id: uuid.UUID
    sequence: int
    event_type: str
    actor: str
    entity_type: str
    entity_id: str
    payload: dict[str, Any]
    previous_hash: str | None
    event_hash: str
    created_at: datetime


class DecisionRequest(BaseModel):
    decision: Literal["accept", "reject"]


class GroupDecisionRequest(DecisionRequest):
    group_key: str = Field(min_length=1, max_length=512)


class GroupRollbackRequest(BaseModel):
    group_key: str = Field(min_length=1, max_length=512)


class SelectionRequest(BaseModel):
    proposal_ids: list[uuid.UUID] | None = None
    group_key: str | None = Field(default=None, min_length=1, max_length=512)

    @model_validator(mode="after")
    def one_selection(self) -> SelectionRequest:
        if bool(self.proposal_ids) == bool(self.group_key):
            raise ValueError("Provide exactly one of proposal_ids or group_key")
        return self


class DecisionResultRead(BaseModel):
    changed: list[ProposalRead]
    skipped_ids: list[uuid.UUID]


class AnalysisResult(BaseModel):
    dataset_id: uuid.UUID
    proposal_count: int
    issue_counts: dict[str, int]
    groups: list[dict[str, object]]


class AuditVerification(BaseModel):
    dataset_id: uuid.UUID
    valid: bool
    event_count: int
    invalid_event_id: str | None = None


# Frontend compatibility contract
class DatasetSummary(BaseModel):
    id: str
    name: str
    fileType: Literal["CSV", "XLSX"]
    status: Literal["ready", "validating", "clean", "failed"]
    rows: int
    columns: int
    sizeBytes: int
    uploadedAt: str
    uploadedBy: str
    cleanRows: int
    issueCount: int
    acceptedChanges: int
    pendingChanges: int
    version: int


class ColumnMeta(BaseModel):
    key: str
    label: str
    type: Literal["string", "number", "date", "email", "currency"]


class DataRow(BaseModel):
    id: str
    index: int
    values: dict[str, str | int | float | bool | None]


class CellChange(BaseModel):
    id: str
    rowId: str
    rowIndex: int
    column: str
    original: Any
    proposed: Any
    confidence: float
    rule: str
    severity: Literal["critical", "warning", "info"]
    category: Literal["format", "missing", "range", "duplicate", "standardization"]
    status: Literal["pending", "accepted", "rejected"]
    reason: str
    groupId: str


class FrontendAuditEvent(BaseModel):
    id: str
    type: Literal["upload", "validation", "proposal", "accept", "reject", "rollback", "export"]
    title: str
    description: str
    actor: str
    createdAt: str
    version: int
    reversible: bool = False
    changeIds: list[str] | None = None


class ReviewWorkspace(BaseModel):
    dataset: DatasetSummary
    columns: list[ColumnMeta]
    rows: list[DataRow]
    changes: list[CellChange]
    audit: list[FrontendAuditEvent]


class DatasetListResponse(BaseModel):
    items: list[DatasetSummary]


class UploadResponse(BaseModel):
    dataset: DatasetSummary


class FrontendDecisionRequest(BaseModel):
    changeIds: list[uuid.UUID] = Field(min_length=1)
    note: str | None = Field(default=None, max_length=1000)


class FrontendDecisionResponse(BaseModel):
    datasetId: str
    decision: Literal["accepted", "rejected"]
    appliedChangeIds: list[str]
    version: int


class FrontendRollbackRequest(BaseModel):
    eventId: uuid.UUID
