/**
 * Only a selection wholly inside one editable passage can be revised.
 * @param {Selection | null} selection
 * @returns {string}
 */
export function selectedPlanText(selection) {
  if (!selection || selection.isCollapsed || selection.rangeCount !== 1) return ''
  const range = selection.getRangeAt(0)
  const start = range.startContainer.nodeType === 1 ? range.startContainer : range.startContainer.parentElement
  const end = range.endContainer.nodeType === 1 ? range.endContainer : range.endContainer.parentElement
  const passage = /** @type {Element | null} */ (start)?.closest('[data-plan-text]')
  if (!passage || passage !== /** @type {Element | null} */ (end)?.closest('[data-plan-text]')) return ''
  const text = selection.toString().trim()
  return text.length <= 1200 ? text : ''
}

/**
 * @param {'SELECTION' | 'FULL'} mode
 * @param {string} selectedText
 * @param {string} feedback
 */
export function revisionPayload(mode, selectedText, feedback) {
  const opinion = feedback.trim()
  if (!opinion || opinion.length > 2000) throw new Error('Enter up to 2000 characters of feedback.')
  if (mode === 'SELECTION' && (!selectedText || selectedText.length > 1200)) {
    throw new Error('Select a passage of up to 1200 characters in this plan.')
  }
  return { mode, selectedText: mode === 'SELECTION' ? selectedText : null, feedback: opinion }
}

/**
 * History can arrive after a user has navigated to another plan or page.
 * @param {number} responseRequest
 * @param {number} currentRequest
 * @param {string} responsePlanId
 * @param {string} currentPlanId
 */
export function isCurrentHistory(responseRequest, currentRequest, responsePlanId, currentPlanId) {
  return responseRequest === currentRequest && responsePlanId === currentPlanId
}
