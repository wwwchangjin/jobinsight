export const limits = {keyMinute:6,keyDay:60,ipMinute:18,ipDay:180,siteDay:500,siteMonth:5000}
export function reserve(sql,now,ip,key) {
  const offset=8*3600000, day=86400000
  const time=new Date(now+offset)
  const nextMonth=Date.UTC(time.getUTCFullYear(),time.getUTCMonth()+1,1)-offset
  const tomorrow=(Math.floor((now+offset)/day)+1)*day-offset
  const minute=(Math.floor(now/60000)+1)*60000
  sql.exec('DELETE FROM counters WHERE expires <= ?',now)
  const entries=[['keyMinute',key,minute],['keyDay',key,tomorrow],['ipMinute',ip,minute],
    ['ipDay',ip,tomorrow],['siteDay','',tomorrow],['siteMonth','',nextMonth]]
  const remaining={}
  for(const [type,id,until] of entries){
    const count=sql.exec('SELECT num FROM counters WHERE name=?',type+id).toArray()[0]?.num||0
    if(count>=limits[type]) return {ok:false,scope:type,retryAfter:Math.ceil((until-now)/1000)}
    remaining[type]=limits[type]-count-1
  }
  for(const [type,id,until] of entries) sql.exec(
    'INSERT INTO counters VALUES(?,1,?) ON CONFLICT(name) DO UPDATE SET num=num+1',type+id,until)
  return {ok:true,remaining}
}
