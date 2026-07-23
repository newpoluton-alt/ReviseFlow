import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createDemoWorkspace } from './data/demo'
import type { ReviewWorkspace } from './types'

const apiMocks = vi.hoisted(() => ({
  listDatasets: vi.fn(),
  getReviewWorkspace: vi.fn(),
  uploadDataset: vi.fn(),
  acceptChanges: vi.fn(),
  rejectChanges: vi.fn(),
  rollback: vi.fn(),
  exportDataset: vi.fn(),
}))

vi.mock('./api/client', () => ({
  apiClient: apiMocks,
}))

import App from './App'

function authoritativeAcceptedWorkspace(): ReviewWorkspace {
  const workspace = createDemoWorkspace()
  const change = workspace.changes[0]
  change.status = 'accepted'
  workspace.dataset.pendingChanges -= 1
  workspace.dataset.acceptedChanges += 1
  workspace.dataset.version += 1
  workspace.audit.unshift({
    id: 'b9d4964f-6e85-4db9-8ff6-51553ad73fe7',
    type: 'accept',
    title: 'Corrections accepted',
    description: 'Corrections accepted: 1 cell change',
    actor: 'development-user',
    createdAt: '2026-07-23T10:30:00.000Z',
    version: workspace.dataset.version,
    reversible: true,
    changeIds: [change.id],
  })
  return workspace
}

describe('App integration states', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  afterEach(() => {
    cleanup()
  })

  it('distinguishes an API-ready empty account from an offline demo', async () => {
    apiMocks.listDatasets.mockResolvedValue([])

    render(<App />)

    expect(await screen.findByText('The API is ready for your first dataset')).toBeInTheDocument()
    expect(screen.getByText('Demo preview')).toBeInTheDocument()
    expect(screen.getByText('Upload to persist')).toBeInTheDocument()
    expect(screen.queryByText('Not persisted')).not.toBeInTheDocument()

    const suggestionsTab = screen.getByRole('tab', { name: /Suggestions/ })
    const historyTab = screen.getByRole('tab', { name: /History/ })
    suggestionsTab.focus()
    fireEvent.keyDown(suggestionsTab, { key: 'ArrowRight' })
    await waitFor(() => expect(historyTab).toHaveFocus())
    expect(historyTab).toHaveAttribute('aria-selected', 'true')
  })

  it('refreshes authoritative live audit state after a decision', async () => {
    const initial = createDemoWorkspace()
    const authoritative = authoritativeAcceptedWorkspace()
    apiMocks.listDatasets.mockResolvedValue([initial.dataset])
    apiMocks.getReviewWorkspace
      .mockResolvedValueOnce(initial)
      .mockResolvedValueOnce(authoritative)
    apiMocks.acceptChanges.mockResolvedValue({
      datasetId: initial.dataset.id,
      decision: 'accepted',
      appliedChangeIds: [initial.changes[0].id],
      version: authoritative.dataset.version,
    })
    apiMocks.rollback.mockResolvedValue(authoritative)

    render(<App />)

    expect(await screen.findByText('Live workspace')).toBeInTheDocument()
    fireEvent.click(screen.getByLabelText('Select change in row 1042, Email'))
    fireEvent.click(screen.getByRole('button', { name: 'Accept 1' }))

    await waitFor(() => expect(apiMocks.getReviewWorkspace).toHaveBeenCalledTimes(2))
    fireEvent.click(screen.getByRole('tab', { name: /History/ }))
    fireEvent.click(screen.getAllByRole('button', { name: 'Roll back this batch' })[0])

    await waitFor(() =>
      expect(apiMocks.rollback).toHaveBeenCalledWith(initial.dataset.id, {
        eventId: 'b9d4964f-6e85-4db9-8ff6-51553ad73fe7',
      }),
    )
  })

  it('moves focus into the upload dialog, traps it, and restores it on close', async () => {
    apiMocks.listDatasets.mockResolvedValue([])
    render(<App />)
    await screen.findByText('The API is ready for your first dataset')

    const uploadButton = screen.getByRole('button', { name: 'Upload' })
    uploadButton.focus()
    fireEvent.click(uploadButton)

    const dialog = screen.getByRole('dialog', { name: 'Upload a dataset' })
    const closeButton = within(dialog).getByRole('button', { name: 'Close upload dialog' })
    const cancelButton = within(dialog).getByRole('button', { name: 'Cancel' })
    expect(closeButton).toHaveFocus()

    fireEvent.keyDown(closeButton, { key: 'Tab', shiftKey: true })
    expect(cancelButton).toHaveFocus()
    fireEvent.click(cancelButton)
    expect(uploadButton).toHaveFocus()
  })

  it('does not replace a failed live export with a partial browser export', async () => {
    const workspace = createDemoWorkspace()
    apiMocks.listDatasets.mockResolvedValue([workspace.dataset])
    apiMocks.getReviewWorkspace.mockResolvedValue(workspace)
    apiMocks.exportDataset.mockRejectedValue(new Error('API unavailable'))
    const createObjectUrl = vi.spyOn(URL, 'createObjectURL')

    render(<App />)

    expect(await screen.findByText('Live workspace')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Export reviewed' }))

    expect(
      await screen.findByText(
        'The complete live dataset could not be exported. No partial file was downloaded.',
      ),
    ).toBeInTheDocument()
    expect(createObjectUrl).not.toHaveBeenCalled()
    createObjectUrl.mockRestore()
  })
})
