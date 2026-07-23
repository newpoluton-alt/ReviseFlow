import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { createDemoWorkspace } from '../data/demo'
import { DataGrid } from './DataGrid'

describe('DataGrid', () => {
  it('renders deterministic original-to-proposed diffs and exposes separate controls', () => {
    const workspace = createDemoWorkspace()
    const change = workspace.changes[0]
    const onToggleChange = vi.fn()
    const onInspect = vi.fn()

    render(
      <DataGrid
        workspace={workspace}
        visibleChanges={[change]}
        selectedIds={new Set()}
        onToggleChange={onToggleChange}
        onToggleRow={vi.fn()}
        onInspect={onInspect}
      />,
    )

    expect(screen.getByText('jordan.lee@acme,com')).toBeInTheDocument()
    expect(screen.getByText('jordan.lee@acme.com')).toBeInTheDocument()

    fireEvent.click(screen.getByLabelText('Select change in row 1042, Email'))
    expect(onToggleChange).toHaveBeenCalledWith(change.id)

    fireEvent.click(screen.getByLabelText('Inspect Valid email value diff in row 1042'))
    expect(onInspect).toHaveBeenCalledWith(change.id)
  })

  it('shows accepted reviewed values when another pending issue keeps the row visible', () => {
    const workspace = createDemoWorkspace()
    const accepted = workspace.changes.find((change) => change.id === 'chg_04')!
    const pending = workspace.changes.find((change) => change.id === 'chg_05')!
    accepted.status = 'accepted'

    render(
      <DataGrid
        workspace={workspace}
        visibleChanges={[pending]}
        selectedIds={new Set()}
        onToggleChange={vi.fn()}
        onToggleRow={vi.fn()}
        onInspect={vi.fn()}
      />,
    )

    expect(screen.getByText('United Kingdom')).toBeInTheDocument()
    expect(screen.queryByText('UK')).not.toBeInTheDocument()
  })
})
