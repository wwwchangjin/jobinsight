/** @param {string} value */
export function parseProfileSkills(value) {
  return [
    ...new Set(
      value
        .split(/[,;，；、\n]/)
        .map((s) => s.trim())
        .filter(Boolean),
    ),
  ]
}
/** @param {{ matchedSkills: string[], missingSkills: string[] }} result */
export function assessmentSummary(result) {
  return `${result.matchedSkills.length} 项匹配，${result.missingSkills.length} 项未匹配`
}
