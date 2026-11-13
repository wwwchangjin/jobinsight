/** @typedef {import('./types').CareerSkillStatistic} CareerSkillStatistic */
/** @typedef {'all' | 'professional' | 'soft' | 'other'} CareerSkillFilter */

export const DEFAULT_SKILL_LIMIT = 20

/**
 * @param {CareerSkillStatistic[]} items
 * @param {CareerSkillFilter} category
 * @returns {CareerSkillStatistic[]}
 */
export function filterCareerSkills(items, category) {
  return [...items]
    .filter((item) => category === 'all' || item.category === category)
    .sort((left, right) =>
      right.job_count - left.job_count
      || left.skill.localeCompare(right.skill, 'zh-CN', { sensitivity: 'base' }),
    )
}

/**
 * @param {CareerSkillStatistic[]} items
 * @param {CareerSkillFilter} category
 * @param {boolean} expanded
 * @param {number} [limit]
 * @returns {CareerSkillStatistic[]}
 */
export function visibleCareerSkills(
  items,
  category,
  expanded,
  limit = DEFAULT_SKILL_LIMIT,
) {
  const filtered = filterCareerSkills(items, category)
  return expanded ? filtered : filtered.slice(0, limit)
}

/** @param {'professional' | 'soft' | 'other'} category */
export function careerSkillCategoryLabel(category) {
  if (category === 'professional') return '专业技能'
  if (category === 'soft') return '软技能'
  return '其他/待分类'
}
