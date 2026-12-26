import assert from 'node:assert/strict'
import test from 'node:test'
import { simulateCoverage } from '../src/coverageModel.js'

const example = {
  earned: 7,
  possible: 11,
  gaps: [
    { key: 'docker', weight: 2 },
    { key: 'fastapi', weight: 2 },
  ],
  peerGaps: [
    { missing: 2, keys: ['docker', 'fastapi'] },
    { missing: 3, keys: ['docker', 'fastapi'] },
    { missing: 1, keys: ['docker'] },
    { missing: 0, keys: [] },
  ],
}

test('simulate one skill without counting an unrelated or repeated selection', () => {
  const plan = simulateCoverage(example, ['docker', 'other', 'docker'])
  assert.deepEqual(plan, { projected: 81.8, extra: 2, improved: 3, complete: 1, total: 4 })
})

test('aggregate at the posting level without counting an already covered peer', () => {
  const before = structuredClone(example)
  const plan = simulateCoverage(example, ['docker', 'fastapi'])
  assert.deepEqual(plan, { projected: 100, extra: 4, improved: 3, complete: 2, total: 4 })
  assert.deepEqual(example, before)
  assert.equal(simulateCoverage(example, []).projected, 63.6)
})

test('an exact half point uses the same rounding as a saved assessment', () => {
  const target = { earned: 1, possible: 16, gaps: [], peerGaps: [] }
  assert.deepEqual(simulateCoverage(target, []), { projected: 6.3, extra: 0, improved: 0, complete: 0, total: 0 })
})
