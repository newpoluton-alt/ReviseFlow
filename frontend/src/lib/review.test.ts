import { describe, expect, it } from 'vitest'
import { createDemoWorkspace } from '../data/demo'
import type { IssueFilters } from '../types'
import {
  applyDecision,
  buildExportCsv,
  filterChanges,
  rollbackEvent,
} from './review'

const baseFilters: IssueFilters = {
  query: '',
  severity: 'all',
  category: 'all',
  confidence: 'all',
  status: 'pending',
}

describe('review state', () => {
  it('combines severity, confidence, and text filters', () => {
    const workspace = createDemoWorkspace()
    const matches = filterChanges(workspace.changes, {
      ...baseFilters,
      query: 'age',
      severity: 'critical',
      confidence: 'review',
    })

    expect(matches.map((change) => change.id)).toEqual(['chg_03', 'chg_08'])
  })

  it('records accepted changes as a reversible audit event', () => {
    const workspace = createDemoWorkspace()
    const updated = applyDecision(
      workspace,
      ['chg_01', 'chg_02'],
      'accepted',
      '2026-07-23T10:30:00.000Z',
    )

    expect(updated.dataset.version).toBe(workspace.dataset.version + 1)
    expect(updated.dataset.pendingChanges).toBe(workspace.dataset.pendingChanges - 2)
    expect(updated.dataset.acceptedChanges).toBe(workspace.dataset.acceptedChanges + 2)
    expect(updated.changes.find((change) => change.id === 'chg_01')?.status).toBe('accepted')
    expect(updated.audit[0]).toMatchObject({
      type: 'accept',
      reversible: true,
      changeIds: ['chg_01', 'chg_02'],
    })
  })

  it('records only corrections that were pending in a decision batch', () => {
    const workspace = createDemoWorkspace()
    const updated = applyDecision(
      workspace,
      ['chg_01', 'chg_13'],
      'accepted',
      '2026-07-23T10:30:00.000Z',
    )

    expect(updated.audit[0].changeIds).toEqual(['chg_01'])
    expect(updated.dataset.acceptedChanges).toBe(workspace.dataset.acceptedChanges + 1)
  })

  it('rolls back an accepted batch without deleting history', () => {
    const accepted = applyDecision(
      createDemoWorkspace(),
      ['chg_01'],
      'accepted',
      '2026-07-23T10:30:00.000Z',
    )
    const rolledBack = rollbackEvent(
      accepted,
      accepted.audit[0].id,
      '2026-07-23T10:31:00.000Z',
    )

    expect(rolledBack.changes.find((change) => change.id === 'chg_01')?.status).toBe('pending')
    expect(rolledBack.audit[0].type).toBe('rollback')
    expect(rolledBack.audit.some((event) => event.type === 'accept')).toBe(true)
  })

  it('exports accepted proposed values while preserving pending originals', () => {
    const accepted = applyDecision(createDemoWorkspace(), ['chg_01'], 'accepted')
    const csv = buildExportCsv(accepted)

    expect(csv).toContain('jordan.lee@acme.com')
    expect(csv).not.toContain('jordan.lee@acme,com')
    expect(csv).toContain('U.S.A.')
  })

  it('exports an accepted null as an empty cell instead of restoring the original', () => {
    const workspace = createDemoWorkspace()
    workspace.changes[0] = {
      ...workspace.changes[0],
      original: 'N/A',
      proposed: null,
      status: 'accepted',
    }
    workspace.rows[0].values.email = 'N/A'

    const firstDataRow = buildExportCsv(workspace).split('\n')[1]

    expect(firstDataRow).toContain('C-1042,Jordan Lee,,United States')
    expect(firstDataRow).not.toContain('N/A')
  })
})
