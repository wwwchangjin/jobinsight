/** @param {import('./types').TaskStatus} current */
export function taskActions(current) {
  /** @type {{ status: import('./types').TaskStatus, label: string }[]} */
  const actions = []
  if (current === 'IN_PROGRESS') actions.push({ status: 'NOT_STARTED', label: '重置' })
  if (current !== 'IN_PROGRESS') actions.push({ status: 'IN_PROGRESS', label: current === 'COMPLETED' ? '重新开始' : '开始' })
  if (current !== 'COMPLETED') actions.push({ status: 'COMPLETED', label: '标为完成' })
  return actions
}

/**
 * @param {import('./types').CareerPlan} plan
 * @param {import('./types').TaskUpdate} update
 */
export function applyTaskUpdate(plan, update) {
  const phases = plan.phases.map(phase => ({
    ...phase,
    tasks: phase.tasks.map(task => task.id === update.task.id ? { ...task, ...update.task } : task),
  }))
  return { ...plan, progress: update.progress, phases }
}
