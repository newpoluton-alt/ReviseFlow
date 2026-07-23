import {
  type ChangeEvent,
  type DragEvent,
  type MouseEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react'
import { apiClient } from './api/client'
import { DataGrid } from './components/DataGrid'
import { Icon, type IconName } from './components/Icon'
import { createDemoWorkspace, recentDatasets } from './data/demo'
import {
  applyDecision,
  buildExportCsv,
  filterChanges,
  formatBytes,
  formatCompactNumber,
  formatCellValue,
  rollbackEvent,
} from './lib/review'
import type {
  AuditEvent,
  CellChange,
  DatasetSummary,
  IssueCategory,
  IssueFilters,
  IssueSeverity,
  ReviewWorkspace,
} from './types'

type DataSource = 'connecting' | 'live' | 'demo'
type PanelTab = 'suggestions' | 'history'

interface ToastState {
  id: number
  title: string
  detail: string
  tone: 'success' | 'info' | 'warning'
}

const defaultFilters: IssueFilters = {
  query: '',
  severity: 'all',
  category: 'all',
  confidence: 'all',
  status: 'pending',
}

const navigation: { label: string; icon: IconName; badge?: string }[] = [
  { label: 'Review', icon: 'grid', badge: '28' },
  { label: 'Datasets', icon: 'database' },
  { label: 'Audit log', icon: 'history' },
  { label: 'Validation rules', icon: 'shield' },
]

const categoryLabels: Record<IssueCategory, string> = {
  format: 'Format',
  missing: 'Missing value',
  range: 'Out of range',
  duplicate: 'Duplicate',
  standardization: 'Standardization',
}

const severityLabels: Record<IssueSeverity, string> = {
  critical: 'Critical',
  warning: 'Warning',
  info: 'Info',
}

function formatRelativeDate(isoDate: string) {
  const date = new Date(isoDate)
  const now = new Date()
  const deltaMinutes = Math.max(0, Math.round((now.getTime() - date.getTime()) / 60_000))
  if (deltaMinutes < 60) return `${deltaMinutes}m ago`
  const hours = Math.floor(deltaMinutes / 60)
  if (hours < 24) return `${hours}h ago`
  return `${Math.floor(hours / 24)}d ago`
}

function formatEventTime(isoDate: string) {
  return new Intl.DateTimeFormat('en-US', {
    hour: 'numeric',
    minute: '2-digit',
  }).format(new Date(isoDate))
}

function reviewRate(dataset: DatasetSummary) {
  if (dataset.rows === 0) return '100.0'
  return ((dataset.cleanRows / dataset.rows) * 100).toFixed(1)
}

function eventIcon(type: AuditEvent['type']): IconName {
  if (type === 'upload') return 'upload'
  if (type === 'export') return 'download'
  if (type === 'accept') return 'check'
  if (type === 'reject') return 'close'
  if (type === 'rollback') return 'undo'
  if (type === 'proposal') return 'sparkles'
  return 'shield'
}

function App() {
  const [workspace, setWorkspace] = useState<ReviewWorkspace>(() => createDemoWorkspace())
  const [dataSource, setDataSource] = useState<DataSource>('connecting')
  const [apiReachable, setApiReachable] = useState(false)
  const [filters, setFilters] = useState<IssueFilters>(defaultFilters)
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set())
  const [inspectedChangeId, setInspectedChangeId] = useState<string>()
  const [panelTab, setPanelTab] = useState<PanelTab>('suggestions')
  const [uploadOpen, setUploadOpen] = useState(false)
  const [mobileNavOpen, setMobileNavOpen] = useState(false)
  const [uploadFile, setUploadFile] = useState<File>()
  const [isDragging, setIsDragging] = useState(false)
  const [isMutating, setIsMutating] = useState(false)
  const [toast, setToast] = useState<ToastState>()
  const searchRef = useRef<HTMLInputElement>(null)
  const toastCounter = useRef(0)

  const showToast = useCallback(
    (title: string, detail: string, tone: ToastState['tone'] = 'info') => {
      toastCounter.current += 1
      setToast({ id: toastCounter.current, title, detail, tone })
    },
    [],
  )

  useEffect(() => {
    let cancelled = false

    async function connect() {
      try {
        const datasets = await apiClient.listDatasets()
        if (cancelled) return
        setApiReachable(true)
        if (datasets.length === 0) {
          setDataSource('demo')
          return
        }
        const reviewWorkspace = await apiClient.getReviewWorkspace(datasets[0].id)
        if (!cancelled) {
          setWorkspace(reviewWorkspace)
          setDataSource('live')
        }
      } catch {
        if (!cancelled) setDataSource('demo')
      }
    }

    void connect()
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    function handleShortcut(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLocaleLowerCase() === 'k') {
        event.preventDefault()
        searchRef.current?.focus()
      }
      if (event.key === 'Escape') {
        if (!isMutating) {
          setUploadOpen(false)
          setUploadFile(undefined)
        }
        setMobileNavOpen(false)
      }
    }
    window.addEventListener('keydown', handleShortcut)
    return () => window.removeEventListener('keydown', handleShortcut)
  }, [isMutating])

  useEffect(() => {
    if (!uploadOpen) return
    const previousOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.body.style.overflow = previousOverflow
    }
  }, [uploadOpen])

  useEffect(() => {
    if (!toast) return
    const timer = window.setTimeout(() => setToast(undefined), 4_400)
    return () => window.clearTimeout(timer)
  }, [toast])

  const visibleChanges = useMemo(
    () => filterChanges(workspace.changes, filters),
    [filters, workspace.changes],
  )
  const visiblePendingIds = useMemo(
    () =>
      visibleChanges
        .filter((change) => change.status === 'pending')
        .map((change) => change.id),
    [visibleChanges],
  )
  const inspectedChange = useMemo(
    () => workspace.changes.find((change) => change.id === inspectedChangeId),
    [inspectedChangeId, workspace.changes],
  )
  const selectedChanges = workspace.changes.filter((change) => selectedIds.has(change.id))
  const issueGroups = useMemo(() => {
    const grouped = new Map<string, CellChange[]>()
    visibleChanges.forEach((change) => {
      const existing = grouped.get(change.groupId) ?? []
      grouped.set(change.groupId, [...existing, change])
    })
    return [...grouped.values()].sort(
      (a, b) => Math.max(...b.map((item) => item.confidence)) - Math.max(...a.map((item) => item.confidence)),
    )
  }, [visibleChanges])
  const issueRowCount = useMemo(
    () => new Set(workspace.changes.map((change) => change.rowId)).size,
    [workspace.changes],
  )

  function updateFilter<K extends keyof IssueFilters>(key: K, value: IssueFilters[K]) {
    setFilters((current) => ({ ...current, [key]: value }))
    setSelectedIds(new Set())
    setInspectedChangeId(undefined)
  }

  function toggleChange(changeId: string) {
    setSelectedIds((current) => {
      const next = new Set(current)
      if (next.has(changeId)) next.delete(changeId)
      else next.add(changeId)
      return next
    })
  }

  function toggleMany(changeIds: string[]) {
    if (changeIds.length === 0) return
    setSelectedIds((current) => {
      const next = new Set(current)
      const allSelected = changeIds.every((id) => next.has(id))
      changeIds.forEach((id) => {
        if (allSelected) next.delete(id)
        else next.add(id)
      })
      return next
    })
  }

  function inspectChange(changeId: string) {
    setInspectedChangeId(changeId)
    setPanelTab('suggestions')
  }

  function handlePanelTabKeyDown(
    event: React.KeyboardEvent<HTMLButtonElement>,
    currentTab: PanelTab,
  ) {
    let nextTab: PanelTab | undefined
    if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
      nextTab = currentTab === 'suggestions' ? 'history' : 'suggestions'
    } else if (event.key === 'Home') {
      nextTab = 'suggestions'
    } else if (event.key === 'End') {
      nextTab = 'history'
    }
    if (!nextTab) return
    event.preventDefault()
    setPanelTab(nextTab)
    window.requestAnimationFrame(() => document.getElementById(`${nextTab}-tab`)?.focus())
  }

  async function performDecision(status: 'accepted' | 'rejected') {
    const changeIds = [...selectedIds]
    if (changeIds.length === 0 || isMutating) return
    setIsMutating(true)
    let savedToApi = false
    try {
      let appliedCount = changeIds.length
      if (dataSource === 'live') {
        const response =
          status === 'accepted'
            ? await apiClient.acceptChanges(workspace.dataset.id, { changeIds })
            : await apiClient.rejectChanges(workspace.dataset.id, { changeIds })
        savedToApi = true
        appliedCount = response.appliedChangeIds.length
        const refreshed = await apiClient.getReviewWorkspace(workspace.dataset.id)
        setWorkspace(refreshed)
      } else {
        setWorkspace((current) => applyDecision(current, changeIds, status))
      }
      setSelectedIds(new Set())
      showToast(
        appliedCount > 0
          ? status === 'accepted'
            ? 'Corrections accepted'
            : 'Corrections rejected'
          : 'Workspace already up to date',
        appliedCount > 0
          ? `${appliedCount} cell${appliedCount === 1 ? '' : 's'} recorded in the immutable audit log.`
          : 'Another reviewer had already resolved the selected corrections.',
        appliedCount > 0 && status === 'accepted' ? 'success' : 'info',
      )
    } catch {
      if (savedToApi) setSelectedIds(new Set())
      showToast(
        savedToApi ? 'Decision saved; refresh needed' : 'Decision was not saved',
        savedToApi
          ? 'The API recorded the decision, but the latest workspace could not be loaded. Reload before making another decision.'
          : 'The workspace is unchanged. Check the API connection and try again.',
        'warning',
      )
    } finally {
      setIsMutating(false)
    }
  }

  async function handleRollback(event: AuditEvent) {
    if (!event.reversible || isMutating) return
    setIsMutating(true)
    try {
      if (dataSource === 'live') {
        const refreshed = await apiClient.rollback(workspace.dataset.id, { eventId: event.id })
        setWorkspace(refreshed)
      } else {
        setWorkspace((current) => rollbackEvent(current, event.id))
      }
      setSelectedIds(new Set())
      showToast(
        `Version ${event.version} rolled back`,
        'Affected cells are restored to pending review. No history was deleted.',
        'success',
      )
    } catch {
      showToast('Rollback failed', 'No changes were made. Please try again.', 'warning')
    } finally {
      setIsMutating(false)
    }
  }

  async function handleExport() {
    try {
      const blob =
        dataSource === 'live'
          ? await apiClient.exportDataset(workspace.dataset.id)
          : new Blob([buildExportCsv(workspace)], { type: 'text/csv;charset=utf-8' })
      const url = URL.createObjectURL(blob)
      const anchor = document.createElement('a')
      const stem = workspace.dataset.name.replace(/\.(csv|xlsx?)$/i, '')
      anchor.href = url
      anchor.download = `${stem}_reviewed.csv`
      anchor.hidden = true
      document.body.append(anchor)
      anchor.click()
      anchor.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 0)
      if (dataSource === 'live') {
        try {
          const refreshed = await apiClient.getReviewWorkspace(workspace.dataset.id)
          setWorkspace(refreshed)
        } catch {
          // The file is already complete and downloaded; a later reload can
          // reconcile the newly recorded export event in the audit timeline.
        }
        showToast(
          'Export ready',
          'The complete reviewed dataset was exported and recorded in the audit log.',
          'success',
        )
      } else {
        showToast(
          'Demo export ready',
          'Accepted suggestions are included in the downloaded CSV.',
          'success',
        )
      }
    } catch {
      showToast(
        'Export failed',
        'The complete live dataset could not be exported. No partial file was downloaded.',
        'warning',
      )
    }
  }

  function validateFile(file?: File) {
    if (!file) return
    const supported = /\.(csv|xlsx)$/i.test(file.name)
    if (!supported) {
      setUploadFile(undefined)
      showToast('Unsupported file type', 'Choose a CSV or XLSX file.', 'warning')
      return
    }
    if (file.size > 50 * 1024 * 1024) {
      setUploadFile(undefined)
      showToast('File is too large', 'The upload limit is 50 MB.', 'warning')
      return
    }
    if (file.size === 0) {
      setUploadFile(undefined)
      showToast('File is empty', 'Choose a CSV or XLSX file that contains data.', 'warning')
      return
    }
    setUploadFile(file)
  }

  function handleDrop(event: DragEvent<HTMLLabelElement>) {
    event.preventDefault()
    setIsDragging(false)
    validateFile(event.dataTransfer.files[0])
  }

  async function handleUpload() {
    if (!uploadFile || isMutating) return
    setIsMutating(true)
    let uploadedToApi = false
    try {
      if (apiReachable) {
        const response = await apiClient.uploadDataset(uploadFile)
        uploadedToApi = true
        const refreshed = await apiClient.getReviewWorkspace(response.dataset.id)
        setWorkspace(refreshed)
        setDataSource('live')
      } else {
        const event: AuditEvent = {
          id: `evt_demo_upload_${Date.now()}`,
          type: 'upload',
          title: 'Demo upload staged',
          description: `${uploadFile.name} · sample validation results shown`,
          actor: 'You',
          createdAt: new Date().toISOString(),
          version: workspace.dataset.version + 1,
        }
        setWorkspace((current) => ({
          ...current,
          dataset: {
            ...current.dataset,
            name: uploadFile.name,
            fileType: uploadFile.name.toLocaleLowerCase().endsWith('.csv') ? 'CSV' : 'XLSX',
            sizeBytes: uploadFile.size,
            uploadedAt: event.createdAt,
            uploadedBy: 'You',
            version: current.dataset.version + 1,
          },
          audit: [event, ...current.audit],
        }))
      }
      setUploadOpen(false)
      setUploadFile(undefined)
      showToast(
        apiReachable ? 'Dataset ready to review' : 'Demo file staged',
        apiReachable
          ? 'Analysis is complete and the original file remains preserved.'
          : 'Sample issues remain visible so you can explore the review flow.',
        'success',
      )
    } catch {
      if (uploadedToApi) {
        setUploadOpen(false)
        setUploadFile(undefined)
        showToast(
          'Upload saved; refresh needed',
          'The original file is preserved in the API, but its review workspace could not be loaded. Reload instead of uploading it again.',
          'warning',
        )
      } else {
        showToast('Upload failed', 'The file was not changed or stored. Please retry.', 'warning')
      }
    } finally {
      setIsMutating(false)
    }
  }

  const sourceLabel =
    dataSource === 'live'
      ? 'Live workspace'
      : dataSource === 'connecting'
        ? 'Connecting'
        : apiReachable
          ? 'API ready'
          : 'Offline demo'
  const allVisibleSelected =
    visiblePendingIds.length > 0 && visiblePendingIds.every((id) => selectedIds.has(id))

  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link">
        Skip to review
      </a>
      <Sidebar
        workspace={workspace}
        dataSource={dataSource}
        apiReachable={apiReachable}
        open={mobileNavOpen}
        onClose={() => setMobileNavOpen(false)}
        onUpload={() => {
          setUploadOpen(true)
          setMobileNavOpen(false)
        }}
        onUnavailable={(label) => {
          setMobileNavOpen(false)
          showToast(`${label} is ready to connect`, 'This prototype opens directly in data review.', 'info')
        }}
      />

      <div className="workspace">
        <header className="topbar">
          <button
            type="button"
            className="icon-button topbar__menu"
            onClick={() => setMobileNavOpen(true)}
            aria-label="Open navigation"
          >
            <Icon name="menu" />
          </button>
          <div className="topbar__crumb">
            <span>Datasets</span>
            <Icon name="chevron" size={14} />
            <strong>{workspace.dataset.name}</strong>
          </div>
          <div className="topbar__actions">
            <span
              className={`source-badge source-badge--${
                dataSource === 'demo' && apiReachable ? 'ready' : dataSource
              }`}
            >
              <span className="source-badge__dot" />
              {sourceLabel}
            </span>
            <button
              type="button"
              className="button button--secondary button--compact topbar__upload"
              onClick={() => setUploadOpen(true)}
            >
              <Icon name="upload" size={16} />
              Upload
            </button>
            <button
              type="button"
              className="icon-button avatar-button"
              aria-label="Open user menu"
            >
              MC
            </button>
          </div>
        </header>

        <main id="main-content" className="main-content">
          {dataSource !== 'live' && (
            <div className={`demo-banner demo-banner--${dataSource}`} role="status">
              <span className="demo-banner__icon">
                <Icon name={dataSource === 'connecting' ? 'activity' : 'sparkles'} size={17} />
              </span>
              <div>
                <strong>
                  {dataSource === 'connecting'
                    ? 'Connecting to the ReviseFlow API'
                    : apiReachable
                      ? 'The API is ready for your first dataset'
                      : 'You’re exploring a safe offline demo'}
                </strong>
                <span>
                  {dataSource === 'connecting'
                    ? 'Sample review data is ready while the connection is checked.'
                    : apiReachable
                      ? 'Sample review data is shown until you upload a CSV or XLSX file to persist.'
                      : 'Decisions stay in this browser session. Uploads use sample validation results.'}
                </span>
              </div>
              <span className="demo-banner__tag">
                {dataSource === 'connecting'
                  ? 'Checking'
                  : apiReachable
                    ? 'Demo preview'
                    : 'Not persisted'}
              </span>
            </div>
          )}

          <section className="dataset-heading" aria-labelledby="dataset-title">
            <div className="dataset-heading__main">
              <div className="file-mark">
                <Icon name="file" size={21} />
                <span>{workspace.dataset.fileType}</span>
              </div>
              <div>
                <div className="dataset-heading__title-row">
                  <h1 id="dataset-title">{workspace.dataset.name}</h1>
                  <span className="status-pill status-pill--review">
                    <span />
                    Review in progress
                  </span>
                </div>
                <p>
                  Uploaded by {workspace.dataset.uploadedBy} ·{' '}
                  {formatRelativeDate(workspace.dataset.uploadedAt)} ·{' '}
                  {formatBytes(workspace.dataset.sizeBytes)} · Version {workspace.dataset.version}
                </p>
              </div>
            </div>
            <div className="dataset-heading__actions">
              <button type="button" className="button button--secondary" onClick={handleExport}>
                <Icon name="download" size={16} />
                Export reviewed
              </button>
              <button
                type="button"
                className="icon-button"
                aria-label="More dataset actions"
                onClick={() =>
                  showToast('Dataset actions', 'Sharing and archiving connect through the live API.', 'info')
                }
              >
                <Icon name="more" />
              </button>
            </div>
          </section>

          <section className="summary-grid" aria-label="Dataset quality summary">
            <article className="metric-card">
              <div className="metric-card__top">
                <span className="metric-card__icon metric-card__icon--blue">
                  <Icon name="database" size={17} />
                </span>
                <span className="metric-card__eyebrow">Dataset</span>
              </div>
              <strong>{formatCompactNumber(workspace.dataset.rows)}</strong>
              <span>{workspace.dataset.columns} columns</span>
            </article>
            <article className="metric-card">
              <div className="metric-card__top">
                <span className="metric-card__icon metric-card__icon--amber">
                  <Icon name="alert" size={17} />
                </span>
                <span className="metric-card__eyebrow">Issues found</span>
              </div>
              <strong>{workspace.dataset.issueCount}</strong>
              <span>
                across {issueRowCount} row{issueRowCount === 1 ? '' : 's'}
              </span>
            </article>
            <article className="metric-card">
              <div className="metric-card__top">
                <span className="metric-card__icon metric-card__icon--teal">
                  <Icon name="sparkles" size={17} />
                </span>
                <span className="metric-card__eyebrow">AI proposals</span>
              </div>
              <strong>{workspace.dataset.pendingChanges}</strong>
              <span>{workspace.dataset.acceptedChanges} accepted</span>
            </article>
            <article className="metric-card metric-card--quality">
              <div className="metric-card__top">
                <span className="metric-card__icon metric-card__icon--green">
                  <Icon name="shield" size={17} />
                </span>
                <span className="metric-card__eyebrow">Clean rows</span>
              </div>
              <div className="quality-value">
                <strong>{reviewRate(workspace.dataset)}%</strong>
                <span>+0.1%</span>
              </div>
              <div className="quality-bar" aria-hidden="true">
                <span style={{ width: `${reviewRate(workspace.dataset)}%` }} />
              </div>
            </article>
          </section>

          <div className="review-layout">
            <section className="review-card" aria-labelledby="review-heading">
              <div className="review-card__header">
                <div>
                  <div className="section-kicker">
                    <Icon name="sparkles" size={15} />
                    AI-assisted review
                  </div>
                  <h2 id="review-heading">Proposed corrections</h2>
                  <p>Compare every value before it reaches the reviewed version.</p>
                </div>
                <div className="review-card__count">
                  <strong>{visibleChanges.length}</strong>
                  <span>shown</span>
                </div>
              </div>

              <div className="filter-toolbar" aria-label="Issue filters">
                <label className="search-field">
                  <Icon name="search" size={16} />
                  <span className="sr-only">Search issues</span>
                  <input
                    ref={searchRef}
                    type="search"
                    value={filters.query}
                    onChange={(event) => updateFilter('query', event.target.value)}
                    placeholder="Search values, rules, or rows"
                  />
                  <kbd>⌘ K</kbd>
                </label>
                <label className="select-field">
                  <Icon name="alert" size={15} />
                  <span className="sr-only">Filter by severity</span>
                  <select
                    value={filters.severity}
                    onChange={(event) =>
                      updateFilter('severity', event.target.value as IssueFilters['severity'])
                    }
                  >
                    <option value="all">All severities</option>
                    <option value="critical">Critical</option>
                    <option value="warning">Warning</option>
                    <option value="info">Info</option>
                  </select>
                </label>
                <label className="select-field">
                  <Icon name="filter" size={15} />
                  <span className="sr-only">Filter by issue type</span>
                  <select
                    value={filters.category}
                    onChange={(event) =>
                      updateFilter('category', event.target.value as IssueFilters['category'])
                    }
                  >
                    <option value="all">All issue types</option>
                    <option value="format">Format</option>
                    <option value="missing">Missing values</option>
                    <option value="range">Out of range</option>
                    <option value="standardization">Standardization</option>
                  </select>
                </label>
                <label className="select-field">
                  <Icon name="sparkles" size={15} />
                  <span className="sr-only">Filter by confidence</span>
                  <select
                    value={filters.confidence}
                    onChange={(event) =>
                      updateFilter('confidence', event.target.value as IssueFilters['confidence'])
                    }
                  >
                    <option value="all">Any confidence</option>
                    <option value="high">90% and above</option>
                    <option value="review">Needs review</option>
                  </select>
                </label>
                <label className="select-field">
                  <Icon name="activity" size={15} />
                  <span className="sr-only">Filter by status</span>
                  <select
                    value={filters.status}
                    onChange={(event) =>
                      updateFilter('status', event.target.value as IssueFilters['status'])
                    }
                  >
                    <option value="pending">Pending only</option>
                    <option value="accepted">Accepted</option>
                    <option value="rejected">Rejected</option>
                    <option value="all">Any status</option>
                  </select>
                </label>
              </div>

              <div className="selection-bar">
                <div className="selection-bar__main">
                  <label className="check-control">
                    <input
                      type="checkbox"
                      checked={allVisibleSelected}
                      ref={(input) => {
                        if (input) {
                          input.indeterminate =
                            selectedIds.size > 0 && !allVisibleSelected
                        }
                      }}
                      disabled={visiblePendingIds.length === 0}
                      onChange={() => toggleMany(visiblePendingIds)}
                      aria-label="Select all visible pending changes"
                    />
                    <span aria-hidden="true">
                      <Icon name="check" size={12} />
                    </span>
                  </label>
                  <span>
                    {selectedIds.size > 0 ? (
                      <>
                        <strong>{selectedIds.size}</strong> selected
                      </>
                    ) : (
                      <>Select changes individually, by row, or by issue group</>
                    )}
                  </span>
                </div>
                <div className="selection-bar__legend">
                  <span>
                    <i className="legend-mark legend-mark--original" />
                    Original
                  </span>
                  <span>
                    <i className="legend-mark legend-mark--proposed" />
                    Proposed
                  </span>
                </div>
              </div>

              <DataGrid
                workspace={workspace}
                visibleChanges={visibleChanges}
                selectedIds={selectedIds}
                inspectedChangeId={inspectedChangeId}
                onToggleChange={toggleChange}
                onToggleRow={toggleMany}
                onInspect={inspectChange}
              />

              <div className="review-footer">
                <span>
                  Showing {visibleChanges.length} of {workspace.changes.length} loaded suggestions ·
                  Original values remain immutable
                </span>
                <div>
                  <button
                    type="button"
                    className="button button--danger-subtle"
                    disabled={selectedIds.size === 0 || isMutating}
                    onClick={() => void performDecision('rejected')}
                  >
                    <Icon name="close" size={16} />
                    Reject{selectedIds.size > 0 ? ` ${selectedIds.size}` : ''}
                  </button>
                  <button
                    type="button"
                    className="button button--primary"
                    disabled={selectedIds.size === 0 || isMutating}
                    onClick={() => void performDecision('accepted')}
                  >
                    <Icon name="check" size={16} />
                    Accept{selectedIds.size > 0 ? ` ${selectedIds.size}` : ''}
                  </button>
                </div>
              </div>
            </section>

            <aside className="context-panel" aria-label="Review context">
              <div className="context-panel__tabs" role="tablist">
                <button
                  id="suggestions-tab"
                  type="button"
                  role="tab"
                  aria-selected={panelTab === 'suggestions'}
                  aria-controls="suggestions-panel"
                  tabIndex={panelTab === 'suggestions' ? 0 : -1}
                  className={panelTab === 'suggestions' ? 'is-active' : ''}
                  onClick={() => setPanelTab('suggestions')}
                  onKeyDown={(event) => handlePanelTabKeyDown(event, 'suggestions')}
                >
                  Suggestions
                  <span>{visibleChanges.length}</span>
                </button>
                <button
                  id="history-tab"
                  type="button"
                  role="tab"
                  aria-selected={panelTab === 'history'}
                  aria-controls="history-panel"
                  tabIndex={panelTab === 'history' ? 0 : -1}
                  className={panelTab === 'history' ? 'is-active' : ''}
                  onClick={() => setPanelTab('history')}
                  onKeyDown={(event) => handlePanelTabKeyDown(event, 'history')}
                >
                  History
                  <span>{workspace.audit.length}</span>
                </button>
              </div>

              {panelTab === 'suggestions' ? (
                <div
                  id="suggestions-panel"
                  className="context-panel__body"
                  role="tabpanel"
                  aria-labelledby="suggestions-tab"
                >
                  {inspectedChange ? (
                    <IssueInspector
                      change={inspectedChange}
                      selected={selectedIds.has(inspectedChange.id)}
                      onToggle={() => toggleChange(inspectedChange.id)}
                      onClose={() => setInspectedChangeId(undefined)}
                    />
                  ) : (
                    <>
                      <div className="panel-heading">
                        <div>
                          <span className="section-kicker">Grouped by rule</span>
                          <h3>Review efficiently</h3>
                        </div>
                        <span className="panel-heading__count">{issueGroups.length}</span>
                      </div>
                      <div className="issue-groups">
                        {issueGroups.map((group) => {
                          const pendingIds = group
                            .filter((change) => change.status === 'pending')
                            .map((change) => change.id)
                          const selected = pendingIds.filter((id) => selectedIds.has(id)).length
                          const representative = group[0]
                          return (
                            <article className="issue-group" key={representative.groupId}>
                              <div className="issue-group__top">
                                <label className="check-control">
                                  <input
                                    type="checkbox"
                                    checked={
                                      pendingIds.length > 0 && selected === pendingIds.length
                                    }
                                    ref={(input) => {
                                      if (input) {
                                        input.indeterminate =
                                          selected > 0 && selected < pendingIds.length
                                      }
                                    }}
                                    disabled={pendingIds.length === 0}
                                    onChange={() => toggleMany(pendingIds)}
                                    aria-label={`Select ${representative.rule} group`}
                                  />
                                  <span aria-hidden="true">
                                    <Icon name="check" size={12} />
                                  </span>
                                </label>
                                <button
                                  type="button"
                                  className="issue-group__inspect"
                                  onClick={() => inspectChange(representative.id)}
                                >
                                  <span
                                    className={`issue-icon issue-icon--${representative.severity}`}
                                  >
                                    <Icon
                                      name={
                                        representative.severity === 'critical'
                                          ? 'alert'
                                          : representative.category === 'standardization'
                                            ? 'layers'
                                            : 'sparkles'
                                      }
                                      size={15}
                                    />
                                  </span>
                                  <span>
                                    <strong>{representative.rule}</strong>
                                    <small>
                                      {group.length} suggestion{group.length === 1 ? '' : 's'} ·{' '}
                                      {categoryLabels[representative.category]}
                                    </small>
                                  </span>
                                  <Icon name="chevron" size={15} />
                                </button>
                              </div>
                              <div className="issue-group__bottom">
                                <span
                                  className={`severity-badge severity-badge--${representative.severity}`}
                                >
                                  {severityLabels[representative.severity]}
                                </span>
                                <span>
                                  {Math.round(
                                    (group.reduce((sum, change) => sum + change.confidence, 0) /
                                      group.length) *
                                      100,
                                  )}
                                  % avg. confidence
                                </span>
                              </div>
                            </article>
                          )
                        })}
                      </div>
                    </>
                  )}
                </div>
              ) : (
                <AuditTimeline
                  events={workspace.audit}
                  isMutating={isMutating}
                  onRollback={(event) => void handleRollback(event)}
                />
              )}

              <div className="context-panel__assurance">
                <Icon name="shield" size={16} />
                <span>
                  <strong>Reversible by design</strong>
                  Every decision creates a new version.
                </span>
              </div>
            </aside>
          </div>
        </main>
      </div>

      {uploadOpen && (
        <UploadDialog
          file={uploadFile}
          isDragging={isDragging}
          isDemo={dataSource !== 'live'}
          willPersist={apiReachable}
          isUploading={isMutating}
          onClose={() => {
            if (isMutating) return
            setUploadOpen(false)
            setUploadFile(undefined)
          }}
          onFile={validateFile}
          onDragging={setIsDragging}
          onDrop={handleDrop}
          onUpload={() => void handleUpload()}
        />
      )}

      {toast && (
        <div className={`toast toast--${toast.tone}`} role="status" key={toast.id}>
          <span className="toast__icon">
            <Icon
              name={toast.tone === 'warning' ? 'alert' : toast.tone === 'success' ? 'check' : 'activity'}
              size={17}
            />
          </span>
          <div>
            <strong>{toast.title}</strong>
            <span>{toast.detail}</span>
          </div>
          <button type="button" onClick={() => setToast(undefined)} aria-label="Dismiss message">
            <Icon name="close" size={15} />
          </button>
        </div>
      )}
    </div>
  )
}

interface SidebarProps {
  workspace: ReviewWorkspace
  dataSource: DataSource
  apiReachable: boolean
  open: boolean
  onClose: () => void
  onUpload: () => void
  onUnavailable: (label: string) => void
}

function Sidebar({
  workspace,
  dataSource,
  apiReachable,
  open,
  onClose,
  onUpload,
  onUnavailable,
}: SidebarProps) {
  return (
    <>
      {open && <button type="button" className="nav-scrim" onClick={onClose} aria-label="Close navigation" />}
      <aside className={`sidebar${open ? ' sidebar--open' : ''}`}>
        <div className="brand">
          <span className="brand__mark" aria-hidden="true">
            <span />
            <span />
            <span />
          </span>
          <span className="brand__word">
            Revise<span>Flow</span>
          </span>
          <button type="button" className="icon-button sidebar__close" onClick={onClose} aria-label="Close navigation">
            <Icon name="close" />
          </button>
        </div>

        <button type="button" className="button button--primary sidebar__upload" onClick={onUpload}>
          <Icon name="upload" size={16} />
          Upload dataset
        </button>

        <nav className="side-nav" aria-label="Primary navigation">
          <span className="side-nav__label">Workspace</span>
          {navigation.map((item, index) => (
            <button
              type="button"
              className={index === 0 ? 'is-active' : ''}
              key={item.label}
              onClick={() => (index === 0 ? onClose() : onUnavailable(item.label))}
            >
              <Icon name={item.icon} size={17} />
              <span>{item.label}</span>
              {item.badge && <small>{workspace.dataset.pendingChanges}</small>}
            </button>
          ))}
        </nav>

        <div className="recent-files">
          <div className="recent-files__heading">
            <span>Recent datasets</span>
            <button type="button" onClick={() => onUnavailable('Datasets')} aria-label="View all datasets">
              View all
            </button>
          </div>
          {recentDatasets.map((dataset, index) => (
            <button
              type="button"
              className={`recent-file${index === 0 ? ' is-active' : ''}`}
              key={dataset.id}
              onClick={() => {
                if (index > 0) onUnavailable(dataset.name)
                else onClose()
              }}
            >
              <span className={`recent-file__icon recent-file__icon--${dataset.fileType.toLocaleLowerCase()}`}>
                <Icon name="file" size={15} />
              </span>
              <span className="recent-file__text">
                <strong>{index === 0 ? workspace.dataset.name : dataset.name}</strong>
                <small>
                  {dataset.issueCount === 0 ? 'Clean' : `${dataset.pendingChanges} to review`} ·{' '}
                  {formatRelativeDate(dataset.uploadedAt)}
                </small>
              </span>
              {dataset.issueCount > 0 && <i />}
            </button>
          ))}
        </div>

        <div className="sidebar__footer">
          <div className="api-state">
            <span
              className={`api-state__pulse api-state__pulse--${
                dataSource === 'demo' && apiReachable ? 'ready' : dataSource
              }`}
            />
            <span>
              <strong>
                {dataSource === 'live'
                  ? 'API connected'
                  : apiReachable
                    ? 'API ready'
                    : 'Demo workspace'}
              </strong>
              <small>
                {dataSource === 'live'
                  ? 'Changes are persisted'
                  : apiReachable
                    ? 'Upload to persist'
                    : 'Local session only'}
              </small>
            </span>
          </div>
          <button type="button" className="sidebar-profile" aria-label="Open profile">
            <span>MC</span>
            <span>
              <strong>Maya Chen</strong>
              <small>Data steward</small>
            </span>
            <Icon name="more" size={16} />
          </button>
        </div>
      </aside>
    </>
  )
}

interface IssueInspectorProps {
  change: CellChange
  selected: boolean
  onToggle: () => void
  onClose: () => void
}

function IssueInspector({ change, selected, onToggle, onClose }: IssueInspectorProps) {
  return (
    <div className="issue-inspector">
      <div className="issue-inspector__header">
        <button type="button" className="panel-back" onClick={onClose}>
          <span>←</span>
          All groups
        </button>
        <button type="button" className="icon-button" onClick={onClose} aria-label="Close issue details">
          <Icon name="close" size={16} />
        </button>
      </div>
      <div className={`issue-inspector__hero issue-inspector__hero--${change.severity}`}>
        <span>
          <Icon name={change.severity === 'critical' ? 'alert' : 'sparkles'} size={18} />
        </span>
        <div>
          <small>{categoryLabels[change.category]}</small>
          <h3>{change.rule}</h3>
        </div>
        <strong>{Math.round(change.confidence * 100)}%</strong>
      </div>
      <dl className="issue-inspector__meta">
        <div>
          <dt>Location</dt>
          <dd>
            Row {change.rowIndex.toLocaleString()} · {change.column.replaceAll('_', ' ')}
          </dd>
        </div>
        <div>
          <dt>Severity</dt>
          <dd>
            <span className={`severity-badge severity-badge--${change.severity}`}>
              {severityLabels[change.severity]}
            </span>
          </dd>
        </div>
      </dl>
      <div className="inspector-diff">
        <span>
          <small>Original</small>
          <strong>{formatCellValue(change.original)}</strong>
        </span>
        <Icon name="arrow" size={16} />
        <span>
          <small>Proposed</small>
          <strong>{formatCellValue(change.proposed)}</strong>
        </span>
      </div>
      <div className="reason-card">
        <span>
          <Icon name="sparkles" size={15} />
        </span>
        <div>
          <strong>Why this change?</strong>
          <p>{change.reason}</p>
        </div>
      </div>
      {change.status === 'pending' ? (
        <button
          type="button"
          className={`button button--wide ${selected ? 'button--selected' : 'button--secondary'}`}
          onClick={onToggle}
        >
          <Icon name={selected ? 'check' : 'layers'} size={16} />
          {selected ? 'Selected for decision' : 'Add to selection'}
        </button>
      ) : (
        <div className={`resolved-note resolved-note--${change.status}`}>
          <Icon name={change.status === 'accepted' ? 'check' : 'close'} size={15} />
          This suggestion was {change.status}.
        </div>
      )}
    </div>
  )
}

interface AuditTimelineProps {
  events: AuditEvent[]
  isMutating: boolean
  onRollback: (event: AuditEvent) => void
}

function AuditTimeline({ events, isMutating, onRollback }: AuditTimelineProps) {
  return (
    <div
      id="history-panel"
      className="audit-panel"
      role="tabpanel"
      aria-labelledby="history-tab"
    >
      <div className="panel-heading">
        <div>
          <span className="section-kicker">Immutable timeline</span>
          <h3>Audit history</h3>
        </div>
        <span className="panel-heading__count">
          v{events.length > 0 ? Math.max(...events.map((event) => event.version)) : 1}
        </span>
      </div>
      <ol className="audit-list">
        {events.map((event) => (
          <li key={event.id}>
            <span className={`audit-list__icon audit-list__icon--${event.type}`}>
              <Icon name={eventIcon(event.type)} size={14} />
            </span>
            <div className="audit-list__content">
              <div>
                <strong>{event.title}</strong>
                <time dateTime={event.createdAt}>{formatEventTime(event.createdAt)}</time>
              </div>
              <p>{event.description}</p>
              <span>
                {event.actor} · v{event.version}
              </span>
              {event.reversible && (
                <button
                  type="button"
                  disabled={isMutating}
                  onClick={() => onRollback(event)}
                >
                  <Icon name="undo" size={13} />
                  Roll back this batch
                </button>
              )}
            </div>
          </li>
        ))}
      </ol>
    </div>
  )
}

interface UploadDialogProps {
  file?: File
  isDragging: boolean
  isDemo: boolean
  willPersist: boolean
  isUploading: boolean
  onClose: () => void
  onFile: (file?: File) => void
  onDragging: (dragging: boolean) => void
  onDrop: (event: DragEvent<HTMLLabelElement>) => void
  onUpload: () => void
}

function UploadDialog({
  file,
  isDragging,
  isDemo,
  willPersist,
  isUploading,
  onClose,
  onFile,
  onDragging,
  onDrop,
  onUpload,
}: UploadDialogProps) {
  const closeButtonRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    const previouslyFocused =
      document.activeElement instanceof HTMLElement ? document.activeElement : undefined
    closeButtonRef.current?.focus()
    return () => previouslyFocused?.focus()
  }, [])

  function handleChange(event: ChangeEvent<HTMLInputElement>) {
    onFile(event.target.files?.[0])
  }

  function handleBackdrop(event: MouseEvent<HTMLDivElement>) {
    if (event.target === event.currentTarget) onClose()
  }

  function handleKeyDown(event: React.KeyboardEvent<HTMLElement>) {
    if (event.key !== 'Tab') return
    const focusable = Array.from(
      event.currentTarget.querySelectorAll<HTMLElement>(
        'button:not([disabled]), input:not([disabled]), [href], [tabindex]:not([tabindex="-1"])',
      ),
    )
    if (focusable.length === 0) return
    const first = focusable[0]
    const last = focusable[focusable.length - 1]
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault()
      last.focus()
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault()
      first.focus()
    }
  }

  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={handleBackdrop}>
      <section
        className="upload-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="upload-title"
        aria-describedby="upload-description"
        aria-busy={isUploading}
        onKeyDown={handleKeyDown}
      >
        <div className="upload-dialog__header">
          <div>
            <span className="section-kicker">
              <Icon name="shield" size={14} />
              Original always preserved
            </span>
            <h2 id="upload-title">Upload a dataset</h2>
            <p id="upload-description">
              We validate a working copy. Your source file is never overwritten.
            </p>
          </div>
          <button
            ref={closeButtonRef}
            type="button"
            className="icon-button"
            disabled={isUploading}
            onClick={onClose}
            aria-label="Close upload dialog"
          >
            <Icon name="close" />
          </button>
        </div>

        {isDemo && (
          <div className="upload-dialog__demo">
            <Icon name="sparkles" size={15} />
            {willPersist
              ? 'Demo data is shown until you upload your first real dataset.'
              : 'Demo mode uses sample validation results and does not persist your file.'}
          </div>
        )}

        <label
          className={`dropzone${isDragging ? ' dropzone--dragging' : ''}${file ? ' dropzone--ready' : ''}`}
          onDragEnter={(event) => {
            event.preventDefault()
            onDragging(true)
          }}
          onDragOver={(event) => event.preventDefault()}
          onDragLeave={() => onDragging(false)}
          onDrop={onDrop}
        >
          <input
            type="file"
            accept=".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            onChange={handleChange}
            aria-label="Choose a CSV or XLSX dataset"
          />
          {file ? (
            <>
              <span className="dropzone__file-icon">
                <Icon name="file" size={25} />
                <small>{file.name.split('.').pop()?.toLocaleUpperCase()}</small>
              </span>
              <strong>{file.name}</strong>
              <p>{formatBytes(file.size)} · Ready to validate</p>
              <span className="dropzone__replace">Choose a different file</span>
            </>
          ) : (
            <>
              <span className="dropzone__icon">
                <Icon name="upload" size={25} />
              </span>
              <strong>Drop a CSV or Excel file here</strong>
              <p>or click to browse from your computer</p>
              <span>CSV or XLSX · up to 50 MB</span>
            </>
          )}
        </label>

        <div className="upload-dialog__features">
          <span>
            <Icon name="shield" size={15} />
            Encrypted storage
          </span>
          <span>
            <Icon name="history" size={15} />
            Immutable history
          </span>
          <span>
            <Icon name="undo" size={15} />
            Cell-level rollback
          </span>
        </div>

        <div className="upload-dialog__footer">
          <button
            type="button"
            className="button button--secondary"
            disabled={isUploading}
            onClick={onClose}
          >
            Cancel
          </button>
          <button
            type="button"
            className="button button--primary"
            disabled={!file || isUploading}
            onClick={onUpload}
          >
            <Icon name={isUploading ? 'activity' : 'sparkles'} size={16} />
            {isUploading
              ? 'Preparing…'
              : willPersist
                ? 'Upload & validate'
                : isDemo
                  ? 'Open demo review'
                  : 'Upload & validate'}
          </button>
        </div>
      </section>
    </div>
  )
}

export default App
