import assert from 'node:assert/strict'
import test from 'node:test'
import { getPlanningKey, removePlanningKey, savePlanningKey } from '../src/planningKeyStorage.ts'

test('reuses a saved key across navigation and reload and isolates accounts', async () => {
  const values = new Map()
  globalThis.window = { sessionStorage: {
    removeItem: key => values.delete(key),
    getItem: key => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
  } }
  try {
    assert.equal(getPlanningKey('first-user'), '')
    savePlanningKey('first-user', '  synthetic-first-key  ')
    assert.equal(getPlanningKey('first-user'), 'synthetic-first-key')
    assert.equal(getPlanningKey('second-user'), '')
    savePlanningKey('second-user', 'synthetic-second-key')
    const reloaded = await import('../src/planningKeyStorage.ts?reload')
    assert.equal(reloaded.getPlanningKey('first-user'), 'synthetic-first-key')
    savePlanningKey('first-user', 'synthetic-replacement-key')
    assert.equal(getPlanningKey('first-user'), 'synthetic-replacement-key')
    assert.equal(getPlanningKey('second-user'), 'synthetic-second-key')
    assert.throws(() => savePlanningKey('first-user', '  '))
    assert.equal(getPlanningKey('first-user'), 'synthetic-replacement-key')
    assert.throws(() => removePlanningKey(''))
    removePlanningKey('first-user')
    assert.equal(reloaded.getPlanningKey('first-user'), '')
    assert.equal(getPlanningKey('second-user'), 'synthetic-second-key')
    assert.equal(getPlanningKey(''), '')
    assert.throws(() => savePlanningKey('', 'synthetic-key'))
  } finally {
    delete globalThis.window
  }
})

test('reports blocked storage without returning a key or silently replacing one', () => {
  globalThis.window = { sessionStorage: {
    getItem: () => { throw new Error('Storage blocked') },
    removeItem: () => { throw new Error('Storage blocked') },
    setItem: () => { throw new Error('Storage blocked') },
  } }
  try {
    assert.equal(getPlanningKey('first-user'), '')
    assert.throws(() => removePlanningKey('first-user'))
    assert.throws(() => savePlanningKey('first-user', 'synthetic-key'))
  } finally {
    delete globalThis.window
  }
})
