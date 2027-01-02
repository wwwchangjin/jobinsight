import { client } from './api'
import type { DistributionItem, Assessment, CareerPlan } from './types'

export interface Resource {
  title: string
  kind: string
  publisher: string
  url: string
}
export type LibraryChannel = 'all' | 'videos' | 'courses' | 'sites'
export interface LibraryPage {
  items: Resource[]
  counts: Record<LibraryChannel, number>
  fallback: Resource[]
}
export interface JobCard {
  source: string
  id: string
  title: string
  company: string | null
  city: string | null
  category: string | null
  salary: string | null
  period: string | null
  education: string
  detailStatus: string
  experience: {
    label: string
    minimum: number | null
    maximum: number | null
    conflict: boolean
    extracted: number | null
  }
}
export interface GroupStats {
  total: number
  full: number
  clean: number
  extracted: number
  assessable: number
  skills: number
  p25: number | null
  p75: number | null
  pairs: number
  monthly: number
  mid: number | null
}
export interface DemandRow {
  key: string
  name: string
  count: number
  type: string
}
export interface Market extends GroupStats {
  demand: DemandRow[]
  skillGroups: DistributionItem[]
  categories: (GroupStats & { label: string; top: { name: string; count: number }[] })[]
  education: DistributionItem[]
  experience: DistributionItem[]
  periods: DistributionItem[]
  sources: DistributionItem[]
  cities: DistributionItem[]
  datasets: string[]
}
export interface Associations {
  total: number
  selected: string
  count: number
  options: { key: string; name: string; count: number; type: string }[]
  related: { key: string; name: string; count: number; total: number; conditional: number; lift: number }[]
  jobs: (JobCard & { keys: string[] })[]
}
export interface ResumeFacts {
  format: string
  pages: number
  ocrPages: number
  characters: number
  education: string | null
  years: number | null
  skills: {
    name: string
    key: string
    line: number
    mentions: number
    evidence: 'listed' | 'action' | 'quantified'
    evidenceLine: number
  }[]
  excluded: string[]
  truncated: boolean
  graduate?: boolean | null
}
export interface TargetSkill {
  name: string
  type: 'professional' | 'soft'
}
export interface PersonalTarget {
  title: string
  category: string | null
  education: string
  experience: string
  skills: TargetSkill[]
}
export interface TargetHint extends TargetSkill {
  sourceRow?: number
  key: string
  optional: boolean
  quote: string
}
export interface TargetPreview {
  education: string
  experience: string
  skills: TargetHint[]
  truncated: boolean
}
export interface BatchRow {
  row: number
  city: string | null
  company: string | null
  target: PersonalTarget
  hints: TargetHint[]
}
export interface BatchImport {
  total: number
  redacted: number
  items: BatchRow[]
  skipped: { row: number; reason: string; duplicate: number | null }[]
}
export interface BatchScores {
  ranking: {
    index: number
    score: number
    sparse: boolean
    earned: number
    matched: string[]
    gaps: string[]
    checks: { education: Criterion; experience: Criterion }
  }[]
  gaps: { name: string; count: number; resources: Resource[] }[]
}
export interface Inputs {
  skills: string[]
  years: number | null
  education: string | null
  graduate: boolean | null
  jobId?: string
  source?: string
  occupation?: string
  personal?: PersonalTarget
}
export interface Requirement {
  key: string
  name: string
  type: string
  weight: number
  quote: string
  resources?: Resource[]
  projected?: number
  peers?: number
  peerTotal?: number
}
export type Criterion = 'open' | 'met' | 'below' | 'review' | 'unknown'
export interface MatchResult {
  assessable: number
  total: number
  withMatch: number
  algorithm: string
  ranking: { job: JobCard; matched: number; total: number; sparse: boolean; score: number }[]
  selected: {
    peerGaps: { missing: number; keys: string[] }[]
    rank: number
    job: JobCard
    score: number
    earned: number
    possible: number
    sparse: boolean
    matched: Requirement[]
    gaps: Requirement[]
    checks: { education: Criterion; experience: Criterion }
    quote: string
    listedEducation: string | null
    jdEducation: string | null
  } | null
}
export function jobLink(job: Pick<JobCard, 'id' | 'source'>) {
  return { name: 'job-detail', params: { jobId: job.id }, query: { source: job.source } }
}
export function resumeLink(job: Pick<JobCard, 'id' | 'source'>) {
  return { name: 'resume', query: { jobId: job.id, source: job.source } }
}
export interface Citation {
  ref: number
  job: JobCard
  quote: string
  sourceLabel: string
  skills: string[]
  educationConflict: boolean
  metrics: { bm25: number; cosine: number; rrf: number }
}
export interface Answer {
  status: 'answered' | 'insufficient'
  documents: number
  matched: number
  criteria: string
  note: string
  answer: string
  version: string
  signature: string
  dimensions: number
  aiStatus: string
  aiSummary?: string
  citations: Citation[]
  highlights: { ref: number; quote: string; topic: string }[]
  points: { label: string; value: number; size: number; unit: string }[]
  learning: { skill: string; resources: Resource[] }[]
}
export const insight = {
  postings: (kind: 'csv' | 'json', data: Blob, signal?: AbortSignal) =>
    client
      .post<BatchImport>('/resume/postings/' + kind, data, {
        signal,
        timeout: 30000,
        headers: { 'Content-Type': 'application/octet-stream' },
      })
      .then((r) => r.data),
  compareList: (profile: Inputs, targets: PersonalTarget[], signal?: AbortSignal) =>
    client
      .post<BatchScores>(
        '/resume/compare-list',
        {
          skills: profile.skills,
          education: profile.education,
          years: profile.years,
          graduate: profile.graduate,
          targets,
        },
        { signal, timeout: 25000 },
      )
      .then((r) => r.data),
  ask: (question: string, occupation: string | undefined, city: string | undefined, key = '') =>
    client
      .post<Answer>(
        '/insight/ask',
        { question, occupation, city, useLLM: !!key },
        { timeout: 65000, headers: key ? { 'X-DeepSeek-API-Key': key } : {} },
      )
      .then((r) => r.data),
  market: (occupation?: string, city?: string) =>
    client.get<Market>('/insight/market', { params: { occupation, city } }).then((r) => r.data),
  associations: (skill?: string, occupation?: string) =>
    client.get<Associations>('/insight/associations', { params: { skill, occupation } }).then((r) => r.data),
  parse: (kind: string, data: Blob, signal?: AbortSignal) =>
    client
      .post<ResumeFacts>('/resume/parse/' + kind, data, {
        timeout: 60000,
        signal,
        headers: { 'Content-Type': 'application/octet-stream' },
      })
      .then((r) => r.data),
  match: (data: Inputs, signal?: AbortSignal) =>
    client.post<MatchResult>('/resume/match', data, { signal }).then((r) => r.data),
  previewTarget: (text: string, signal?: AbortSignal) =>
    client.post<TargetPreview>('/resume/target', { text }, { signal }).then((r) => r.data),
  save: (job: JobCard, resumeSkills: string[], prioritySkills: string[], personal?: PersonalTarget) =>
    client
      .post<Assessment>(
        '/assessments',
        personal
          ? { personal, resumeSkills, prioritySkills }
          : { jobId: job.id, source: job.source, resumeSkills, prioritySkills },
      )
      .then((r) => r.data),
  library: (query: string, channel: LibraryChannel, offset: number, limit: number, signal?: AbortSignal) =>
    client
      .post<LibraryPage>('/learning/library', { query, channel, offset, limit }, { signal })
      .then((r) => r.data),
  resources: (skills: string[]) =>
    client.post<Record<string, Resource[]>>('/learning/resources', { skills }).then((r) => r.data),
  localPlan: (assessmentId: string, weeklyHours = 6) =>
    client.post<CareerPlan>('/career-plans/local', { assessmentId, weeklyHours }).then((r) => r.data),
}
