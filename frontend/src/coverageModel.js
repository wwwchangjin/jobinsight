/**
 * A local preview over verified gaps. It must never modify the resume or its saved score.
 * @param {{earned:number, possible:number, gaps: {key:string,weight:number}[], peerGaps: {missing:number, keys:string[]}[]}} target
 * @param {string[]} choices
 */
export function simulateCoverage(target, choices) {
  const keys = new Set(choices)
  const chosen = target.gaps.filter((skill) => keys.has(skill.key))
  const selected = new Set(chosen.map((skill) => skill.key))
  const extra = chosen.reduce((sum, skill) => sum + skill.weight, 0)
  const numerator = target.earned + extra
  const projected = target.possible ? Math.round((1000 * numerator) / target.possible) / 10 : 0
  let improved = 0
  let complete = 0
  for (const peer of target.peerGaps) {
    const count = peer.keys.filter((key) => selected.has(key)).length
    if (count > 0) {
      improved++
      if (count === peer.missing) complete++
    }
  }
  return { projected, extra, improved, complete, total: target.peerGaps.length }
}
