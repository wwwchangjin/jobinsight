import test from 'node:test'
import assert from 'node:assert/strict'
import { DatabaseSync } from 'node:sqlite'
import { reserve, limits } from './limits.mjs'

function create() {
  const db = new DatabaseSync(':memory:')
  db.exec('CREATE TABLE counters (name TEXT PRIMARY KEY, num INTEGER, expires INTEGER)')
  return {exec(query,...args) {
    const rows=db.prepare(query).all(...args)
    return {toArray:()=>rows}
  }}
}
const start=Date.UTC(2026,0,31,15,58)
test('minute windows and rejection without double counting',()=>{
  const sql=create()
  for(let i=0;i<6;i++) assert.ok(reserve(sql,start,'ip','one').ok)
  assert.equal(reserve(sql,start,'ip','one').scope,'keyMinute')
  const after=reserve(sql,start+60000,'ip','one')
  assert.equal(after.remaining.keyDay,53)
  assert.equal(after.remaining.siteMonth,4993)
})
test('IP cap applies across keys',()=>{
  const sql=create()
  for(let i=0;i<18;i++) assert.ok(reserve(sql,start,'ip',String(i)).ok)
  assert.equal(reserve(sql,start,'ip','another').scope,'ipMinute')
})
test('daily and monthly counters reset at midnight in Beijing',()=>{
  for(const type of ['keyDay','ipDay','siteDay','siteMonth']){
    const sql=create()
    reserve(sql,start,'ip','key')
    sql.exec('UPDATE counters SET num=? WHERE name LIKE ?',limits[type],type+'%')
    assert.equal(reserve(sql,start+60000,'ip','key').scope,type)
    assert.ok(reserve(sql,start+120000,'ip','key').ok)
  }
})
