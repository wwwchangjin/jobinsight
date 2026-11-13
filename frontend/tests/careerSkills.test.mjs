import assert from 'node:assert/strict'
import test from 'node:test'
import {
  filterCareerSkills,
  visibleCareerSkills,
} from '../src/careerSkills.js'

const rows = Array.from({ length: 25 }, (_, index) => ({
  skill: `skill-${String(index).padStart(2, '0')}`,
  category: index % 3 === 0 ? 'soft' : (index % 3 === 1 ? 'professional' : 'other'),
  job_count: 25 - index,
  sample_size: 30,
  matched: false,
}))

test('default view is the stable top 20 by distinct-job count', () => {
  const visible = visibleCareerSkills(rows, 'all', false)
  assert.equal(visible.length, 20)
  assert.equal(visible[0].job_count, 25)
  assert.equal(visible.at(-1).job_count, 6)
})

test('expand and collapse use the same complete filtered set', () => {
  assert.equal(visibleCareerSkills(rows, 'all', true).length, 25)
  assert.equal(visibleCareerSkills(rows, 'all', false).length, 20)
})

test('category switching filters before applying the top limit', () => {
  const soft = filterCareerSkills(rows, 'soft')
  assert.ok(soft.length > 0)
  assert.ok(soft.every((item) => item.category === 'soft'))
  assert.deepEqual(visibleCareerSkills(rows, 'soft', false), soft)
})

test('equal frequencies use a stable skill-name secondary order', () => {
  const ordered = filterCareerSkills([
    { skill: 'Python', category: 'professional', job_count: 2 },
    { skill: 'Java', category: 'professional', job_count: 2 },
  ], 'professional')
  assert.deepEqual(ordered.map((item) => item.skill), ['Java', 'Python'])
})
