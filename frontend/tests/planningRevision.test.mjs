import assert from 'node:assert/strict'
import test from 'node:test'
import { isCurrentHistory, revisionPayload, selectedPlanText } from '../src/planningRevision.js'

function selection(text, startPassage, endPassage = startPassage) {
  return {
    isCollapsed: false,
    rangeCount: 1,
    toString: () => text,
    getRangeAt: () => ({
      startContainer: { nodeType: 3, parentElement: { closest: () => startPassage } },
      endContainer: { nodeType: 3, parentElement: { closest: () => endPassage } },
    }),
  }
}

test('captures a passage selection and excludes selections spanning unrelated fields', () => {
  const passage = {}
  assert.equal(selectedPlanText(selection(' Practice SQL ', passage)), 'Practice SQL')
  assert.equal(selectedPlanText(selection('two fields', passage, {})), '')
  assert.equal(selectedPlanText(selection('outside plan', null)), '')
  assert.equal(selectedPlanText(selection('x'.repeat(1201), passage)), '')
  assert.equal(selectedPlanText(null), '')
})

test('sends user feedback with the explicit selected scope', () => {
  assert.deepEqual(revisionPayload('SELECTION', 'Practice SQL', '  Use a toy dataset\nwith joins.  '), {
    mode: 'SELECTION', selectedText: 'Practice SQL', feedback: 'Use a toy dataset\nwith joins.',
  })
  assert.deepEqual(revisionPayload('FULL', 'previous selection', 'Reduce scope'), {
    mode: 'FULL', selectedText: null, feedback: 'Reduce scope',
  })
  assert.throws(() => revisionPayload('SELECTION', '', 'Improve'))
  assert.throws(() => revisionPayload('FULL', '', ' '))
  assert.throws(() => revisionPayload('FULL', '', 'x'.repeat(2001)))
})

test('discards late history responses after navigation or pagination', () => {
  assert.equal(isCurrentHistory(4, 4, 'plan-a', 'plan-a'), true)
  assert.equal(isCurrentHistory(3, 4, 'plan-a', 'plan-a'), false)
  assert.equal(isCurrentHistory(4, 4, 'plan-a', 'plan-b'), false)
})
