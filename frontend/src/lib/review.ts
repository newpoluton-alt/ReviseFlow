import type {
  CellChange,
  CellValue,
  DataRow,
  IssueFilters,
  IssueStatus,
  ReviewWorkspace,
} from '../types'

export function filterChanges(changes: CellChange[], filters: IssueFilters): CellChange[] {
  const query = filters.query.trim().toLocaleLowerCase()

  return changes.filter((change) => {
    if (filters.severity !== 'all' && change.severity !== filters.severity) return false
    if (filters.category !== 'all' && change.category !== filters.category) return false
    if (filters.status !== 'all' && change.status !== filters.status) return false
    if (filters.confidence === 'high' && change.confidence < 0.9) return false
    if (filters.confidence === 'review' && change.confidence >= 0.9) return false
    if (!query) return true

    const searchable = [
      change.column,
      change.rule,
      change.reason,
      String(change.original ?? ''),
      String(change.proposed ?? ''),
      String(change.rowIndex),
    ]
      .join(' ')
      .toLocaleLowerCase()

    return searchable.includes(query)
  })
}

export function applyDecision(
  workspace: ReviewWorkspace,
  changeIds: string[],
  status: Exclude<IssueStatus, 'pending'>,
  now = new Date().toISOString(),
): ReviewWorkspace {
  if (changeIds.length === 0) return workspace
  const requestedIds = new Set(changeIds)
  const appliedIds = workspace.changes
    .filter((change) => requestedIds.has(change.id) && change.status === 'pending')
    .map((change) => change.id)
  const targetIds = new Set(appliedIds)
  const appliedCount = appliedIds.length

  if (appliedCount === 0) return workspace

  const version = workspace.dataset.version + 1
  const actor = 'You'
  const verb = status === 'accepted' ? 'accepted' : 'rejected'

  return {
    ...workspace,
    dataset: {
      ...workspace.dataset,
      version,
      pendingChanges: Math.max(0, workspace.dataset.pendingChanges - appliedCount),
      acceptedChanges:
        workspace.dataset.acceptedChanges + (status === 'accepted' ? appliedCount : 0),
    },
    changes: workspace.changes.map((change) =>
      targetIds.has(change.id) && change.status === 'pending' ? { ...change, status } : change,
    ),
    audit: [
      {
        id: `evt_${status}_${version}_${now}`,
        type: status === 'accepted' ? 'accept' : 'reject',
        title: `${appliedCount} correction${appliedCount === 1 ? '' : 's'} ${verb}`,
        description: `Selection applied as version ${version}`,
        actor,
        createdAt: now,
        version,
        reversible: status === 'accepted',
        changeIds: appliedIds,
      },
      ...workspace.audit,
    ],
  }
}

export function rollbackEvent(
  workspace: ReviewWorkspace,
  eventId: string,
  now = new Date().toISOString(),
): ReviewWorkspace {
  const event = workspace.audit.find((entry) => entry.id === eventId)
  if (!event?.reversible || !event.changeIds?.length) return workspace

  const targetIds = new Set(event.changeIds)
  const reverted = workspace.changes.filter(
    (change) => targetIds.has(change.id) && change.status === 'accepted',
  ).length
  if (reverted === 0) return workspace

  const version = workspace.dataset.version + 1
  return {
    ...workspace,
    dataset: {
      ...workspace.dataset,
      version,
      pendingChanges: workspace.dataset.pendingChanges + reverted,
      acceptedChanges: Math.max(0, workspace.dataset.acceptedChanges - reverted),
    },
    changes: workspace.changes.map((change) =>
      targetIds.has(change.id) && change.status === 'accepted'
        ? { ...change, status: 'pending' }
        : change,
    ),
    audit: [
      {
        id: `evt_rollback_${version}_${now}`,
        type: 'rollback',
        title: `Version ${event.version} rolled back`,
        description: `${reverted} correction${reverted === 1 ? '' : 's'} restored for review`,
        actor: 'You',
        createdAt: now,
        version,
        reversible: false,
      },
      ...workspace.audit.map((entry) =>
        entry.id === eventId ? { ...entry, reversible: false } : entry,
      ),
    ],
  }
}

export function resolvedCellValue(
  row: DataRow,
  change: CellChange | undefined,
): CellValue {
  if (change?.status === 'accepted') return change.proposed
  return row.values[change?.column ?? '']
}

function escapeCsv(value: CellValue): string {
  if (value === null) return ''
  const text = String(value)
  if (!/[",\r\n]/.test(text)) return text
  return `"${text.replaceAll('"', '""')}"`
}

export function buildExportCsv(workspace: ReviewWorkspace): string {
  const header = workspace.columns.map((column) => escapeCsv(column.label)).join(',')
  const rows = workspace.rows.map((row) => {
    const values = workspace.columns.map((column) => {
      const acceptedChange = workspace.changes.find(
        (change) =>
          change.rowId === row.id &&
          change.column === column.key &&
          change.status === 'accepted',
      )
      return escapeCsv(
        acceptedChange ? acceptedChange.proposed : row.values[column.key],
      )
    })
    return values.join(',')
  })
  return [header, ...rows].join('\n')
}

export function formatCellValue(value: CellValue, type?: string): string {
  if (value === null || value === '') return 'Empty'
  if (type === 'currency' && typeof value === 'number') {
    return new Intl.NumberFormat('en-US', {
      style: 'currency',
      currency: 'USD',
      maximumFractionDigits: 2,
    }).format(value)
  }
  return String(value)
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 ** 2).toFixed(1)} MB`
}

export function formatCompactNumber(value: number): string {
  return new Intl.NumberFormat('en-US', { notation: 'compact' }).format(value)
}
