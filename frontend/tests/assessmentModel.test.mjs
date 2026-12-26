import assert from 'node:assert/strict'
import test from 'node:test'
import { parseProfileSkills, assessmentSummary } from '../src/assessmentModel.js'
test('profile input accepts distinct delimited entries without computing matches', () => {
  assert.deepEqual(parseProfileSkills(' Python, SQL;Python\n JavaScript, '), ['Python', 'SQL', 'JavaScript'])
})
test('Chinese input and technical punctuation are preserved', () => {
  assert.deepEqual(parseProfileSkills('Git、C++，SQL；C#、Git\nNode.js'), ['Git', 'C++', 'SQL', 'C#', 'Node.js'])
})
test('empty profile stays empty instead of inventing a default skill', () => {
  assert.deepEqual(parseProfileSkills(' , ;\n'), [])
})
test('assessment summary reports the server-provided skill sets', () => {
  assert.equal(
    assessmentSummary({ matchedSkills: ['SQL'], missingSkills: ['Java', 'Git'] }),
    '1 项匹配，2 项未匹配',
  )
})
test('historical draft fields never produce a percentage or numerical rating', () => {
  const summary = assessmentSummary({ matchedSkills: [], missingSkills: ['SQL'], score: 100 })
  assert.equal(summary, '0 项匹配，1 项未匹配')
  assert.ok(!summary.includes('%'))
  assert.ok(!summary.includes('100'))
})
