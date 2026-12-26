import assert from 'node:assert/strict'
import test from 'node:test'
import { applyTaskUpdate, taskActions } from '../src/planningModel.js'

test('presents valid task transitions from the main contract', () => {
  assert.deepEqual(taskActions('NOT_STARTED').map(action => action.status), ['IN_PROGRESS', 'COMPLETED'])
  assert.deepEqual(taskActions('IN_PROGRESS').map(action => action.status), ['NOT_STARTED', 'COMPLETED'])
  assert.deepEqual(taskActions('COMPLETED').map(action => action.status), ['IN_PROGRESS'])
})

test('merges the abbreviated task update and uses server progress unchanged', () => {
  const first = { id: 'one', title: 'Join samples', status: 'NOT_STARTED', skillName: 'SQL', estimatedHours: 2 }
  const second = { id: 'two', status: 'COMPLETED' }
  const plan = { id: 'plan', phases: [{ id: 'practice', tasks: [first, second] }] }
  const progress = { completedTasks: 2, totalTasks: 2, percent: 100 }
  const update = { task: { id: 'one', title: 'Join samples', status: 'COMPLETED' }, progress }
  const changed = applyTaskUpdate(plan, update)
  assert.deepEqual(changed.phases[0].tasks[0], { ...first, status: 'COMPLETED' })
  assert.equal(changed.phases[0].tasks[1], second)
  assert.equal(changed.progress, progress)
  assert.equal(plan.phases[0].tasks[0].status, 'NOT_STARTED')
})
