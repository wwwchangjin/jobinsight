import { reactive } from 'vue'
import type { Inputs, MatchResult, ResumeFacts, TargetHint } from './insight'

// Only confirmed fields survive an in-tab login redirect. Never store file bytes or free text.
export interface ResumeState {
  facts?: ResumeFacts
  hints: TargetHint[]
  priority: string[]
  form: Inputs
  result?: MatchResult
  stage: number
  savedId?: string
}
function empty(): ResumeState {
  return {
    stage: 0,
    hints: [],
    priority: [],
    form: { skills: [], education: null, years: null, graduate: null },
    facts: undefined,
    result: undefined,
    savedId: undefined,
  }
}
export const resume = reactive<ResumeState>(empty())
export function clearResume() {
  Object.assign(resume, empty())
}
