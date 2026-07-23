export type CellValue = string | number | boolean | null

export type DatasetStatus = 'ready' | 'validating' | 'clean' | 'failed'
export type IssueSeverity = 'critical' | 'warning' | 'info'
export type IssueStatus = 'pending' | 'accepted' | 'rejected'
export type IssueCategory =
  | 'format'
  | 'missing'
  | 'range'
  | 'duplicate'
  | 'standardization'

export interface DatasetSummary {
  id: string
  name: string
  fileType: 'CSV' | 'XLSX'
  status: DatasetStatus
  rows: number
  columns: number
  sizeBytes: number
  uploadedAt: string
  uploadedBy: string
  cleanRows: number
  issueCount: number
  acceptedChanges: number
  pendingChanges: number
  version: number
}

export interface ColumnMeta {
  key: string
  label: string
  type: 'string' | 'number' | 'date' | 'email' | 'currency'
}

export interface DataRow {
  id: string
  index: number
  values: Record<string, CellValue>
}

export interface CellChange {
  id: string
  rowId: string
  rowIndex: number
  column: string
  original: CellValue
  proposed: CellValue
  confidence: number
  rule: string
  severity: IssueSeverity
  category: IssueCategory
  status: IssueStatus
  reason: string
  groupId: string
}

export type AuditEventType =
  | 'upload'
  | 'validation'
  | 'proposal'
  | 'accept'
  | 'reject'
  | 'rollback'
  | 'export'

export interface AuditEvent {
  id: string
  type: AuditEventType
  title: string
  description: string
  actor: string
  createdAt: string
  version: number
  reversible?: boolean
  changeIds?: string[]
}

export interface ReviewWorkspace {
  dataset: DatasetSummary
  columns: ColumnMeta[]
  rows: DataRow[]
  changes: CellChange[]
  audit: AuditEvent[]
}

export interface DecisionPayload {
  changeIds: string[]
  note?: string
}

export interface DecisionResponse {
  datasetId: string
  decision: 'accepted' | 'rejected'
  appliedChangeIds: string[]
  version: number
}

export interface RollbackPayload {
  eventId: string
}

export interface UploadResponse {
  dataset: DatasetSummary
}

export interface IssueFilters {
  query: string
  severity: IssueSeverity | 'all'
  category: IssueCategory | 'all'
  confidence: 'all' | 'high' | 'review'
  status: IssueStatus | 'all'
}
