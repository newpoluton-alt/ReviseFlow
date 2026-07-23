import { useMemo } from 'react'
import { formatCellValue } from '../lib/review'
import type { CellChange, ReviewWorkspace } from '../types'
import { Icon } from './Icon'

interface DataGridProps {
  workspace: ReviewWorkspace
  visibleChanges: CellChange[]
  selectedIds: Set<string>
  inspectedChangeId?: string
  onToggleChange: (changeId: string) => void
  onToggleRow: (changeIds: string[]) => void
  onInspect: (changeId: string) => void
}

function confidenceLabel(confidence: number) {
  return `${Math.round(confidence * 100)}%`
}

export function DataGrid({
  workspace,
  visibleChanges,
  selectedIds,
  inspectedChangeId,
  onToggleChange,
  onToggleRow,
  onInspect,
}: DataGridProps) {
  const visibleIds = useMemo(
    () => new Set(visibleChanges.map((change) => change.id)),
    [visibleChanges],
  )
  const visibleRowIds = useMemo(
    () => new Set(visibleChanges.map((change) => change.rowId)),
    [visibleChanges],
  )
  const visibleRows = workspace.rows.filter((row) => visibleRowIds.has(row.id))

  if (visibleRows.length === 0) {
    return (
      <div className="empty-state">
        <div className="empty-state__icon">
          <Icon name="check" size={22} />
        </div>
        <h3>No issues match these filters</h3>
        <p>Adjust your filters or search to bring suggestions back into view.</p>
      </div>
    )
  }

  return (
    <div className="data-grid-scroll">
      <table className="data-grid">
        <caption className="sr-only">
          Dataset rows with original and proposed correction values
        </caption>
        <thead>
          <tr>
            <th className="data-grid__select-col">
              <span className="sr-only">Select row</span>
            </th>
            <th className="data-grid__row-col">Row</th>
            {workspace.columns.map((column) => (
              <th key={column.key}>
                <span>{column.label}</span>
                <small>{column.type}</small>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {visibleRows.map((row) => {
            const rowChanges = workspace.changes.filter(
              (change) =>
                change.rowId === row.id &&
                change.status === 'pending' &&
                visibleIds.has(change.id),
            )
            const selectedCount = rowChanges.filter((change) => selectedIds.has(change.id)).length
            const isRowSelected = rowChanges.length > 0 && selectedCount === rowChanges.length
            const isIndeterminate = selectedCount > 0 && selectedCount < rowChanges.length

            return (
              <tr key={row.id}>
                <td className="data-grid__select-col">
                  <label className="check-control">
                    <input
                      type="checkbox"
                      checked={isRowSelected}
                      ref={(input) => {
                        if (input) input.indeterminate = isIndeterminate
                      }}
                      disabled={rowChanges.length === 0}
                      onChange={() => onToggleRow(rowChanges.map((change) => change.id))}
                      aria-label={`Select all pending changes in row ${row.index}`}
                    />
                    <span aria-hidden="true">
                      <Icon name="check" size={12} />
                    </span>
                  </label>
                </td>
                <td className="data-grid__row-col">
                  <span className="row-number">{row.index.toLocaleString()}</span>
                </td>
                {workspace.columns.map((column) => {
                  const change = workspace.changes.find(
                    (candidate) =>
                      candidate.rowId === row.id && candidate.column === column.key,
                  )
                  const isVisibleChange = change ? visibleIds.has(change.id) : false

                  if (!change || !isVisibleChange) {
                    const displayedValue =
                      change?.status === 'accepted'
                        ? change.proposed
                        : row.values[column.key]
                    return (
                      <td key={column.key} className="data-cell">
                        <span className={displayedValue === '' ? 'empty-value' : undefined}>
                          {formatCellValue(displayedValue, column.type)}
                        </span>
                      </td>
                    )
                  }

                  const isSelected = selectedIds.has(change.id)
                  const isInspected = inspectedChangeId === change.id

                  return (
                    <td
                      key={column.key}
                      className={`data-cell data-cell--changed data-cell--${change.status}${
                        isInspected ? ' data-cell--inspected' : ''
                      }`}
                    >
                      <div className="cell-diff">
                        <span className="cell-diff__topline">
                          {change.status === 'pending' ? (
                            <label
                              className="check-control check-control--cell"
                            >
                              <input
                                type="checkbox"
                                checked={isSelected}
                                onChange={() => onToggleChange(change.id)}
                                aria-label={`Select change in row ${row.index}, ${column.label}`}
                              />
                              <span aria-hidden="true">
                                <Icon name="check" size={11} />
                              </span>
                            </label>
                          ) : (
                            <span className={`decision-mark decision-mark--${change.status}`}>
                              <Icon
                                name={change.status === 'accepted' ? 'check' : 'close'}
                                size={11}
                              />
                            </span>
                          )}
                          <button
                            type="button"
                            className="cell-diff__inspect"
                            onClick={() => onInspect(change.id)}
                            aria-label={`Inspect ${change.rule} suggestion in row ${row.index}`}
                          >
                            <span className={`severity-dot severity-dot--${change.severity}`} />
                            <span className="cell-diff__rule">{change.rule}</span>
                            <span
                              className={`confidence confidence--${
                                change.confidence >= 0.9 ? 'high' : 'review'
                              }`}
                            >
                              {confidenceLabel(change.confidence)}
                            </span>
                          </button>
                        </span>
                        <button
                          type="button"
                          className="cell-diff__values"
                          onClick={() => onInspect(change.id)}
                          aria-label={`Inspect ${change.rule} value diff in row ${row.index}`}
                        >
                          <span className="cell-diff__original">
                            {formatCellValue(change.original, column.type)}
                          </span>
                          <Icon name="arrow" size={12} />
                          <span className="cell-diff__proposed">
                            {formatCellValue(change.proposed, column.type)}
                          </span>
                        </button>
                      </div>
                    </td>
                  )
                })}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
