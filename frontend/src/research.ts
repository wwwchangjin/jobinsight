import { client } from './api'
import type { GroupStats, JobCard } from './insight'
import type { DistributionItem } from './types'

export type Strategy = 'adaptive' | 'sequential'
export type Scenario = 'normal' | 'retry' | 'limited'
export type Stage = 'complete' | 'budget' | 'restricted'
export interface Options {
  budget: number
  strategy: Strategy
  scenario: Scenario
  compare: boolean
}
export interface Run {
  strategy: Strategy
  coverage: DistributionItem[]
  covered: number
  requests: number
  details: number
  clean: number
  stop: Stage
}
export interface Replay extends Options, Run {
  pages: number
  listings: number
  duplicates: number
  jobs: number
  joined: number
  inserted: number
  elapsed: number
  log: { action: string; target: string; status: number; reason: string }[]
  issues: { id: string; reason: string }[]
  skills: { accepted?: number; needs_review?: number; filtered?: number; quarantined?: number }
  example: {
    id: string
    title: string
    before: string
    after: string
    flags: string[]
    extracted: { education: string; years: number; professional: string[]; soft: string[] }
    supplement: Record<string, string> | null
  } | null
  comparison?: Run
}

export type Kind = 'education' | 'experience' | 'skill' | 'cleaning'
export type State = 'agree' | 'reject' | 'unsure' | 'pending'
export interface Review {
  key: string
  job: JobCard
  kind: Kind
  before: string
  after: string
  reason: string
  quote: string
  state: State
  version: number
}
export interface ReviewPage {
  total: number
  offset: number
  limit: number
  counts: Record<State, number>
  items: Review[]
}
export interface Metric {
  tp: number
  fp: number
  fn: number
  precision: number
  recall: number
  f1: number
}
export type ScoreGroup = 'combined' | 'professional' | 'soft'
export interface Scores extends Record<ScoreGroup, Metric> {
  education?: number
  experience?: number
}
export type Method = 'traditional' | 'deepseek' | 'union'
export type Methods = Record<Method, Scores>
export interface Benchmark {
  count: number
  metrics: Methods
  categories: { label: string; count: number; metrics: Methods }[]
  deltaInterval: number[]
  repetitions: number
}
export interface PublicSummary {
  records: number
  openings: number
  knownOpenings: number
  medianLength: number
  short: number
  long: number
  forms: DistributionItem[]
  months: DistributionItem[]
  date: string
  provider: string
}
export interface Quality {
  retrieval: {
    mode: 'synthetic' | 'annotated'
    candidates: number
    count: number
    hit1: number
    hit3: number
    hit5: number
    mrr: number
    methods: { label: string; hit1: number; hit3: number; hit5: number; mrr: number }[]
    items: { query: string; expected: string; rank: number | null; first: string }[]
  } | null
  summary: GroupStats
  conflicts: Record<Kind, number>
  history: {
    total: number
    incoming: number
    duplicates: number
    inserted: number
    successful: number
    recent: {
      source: string
      started: string
      status: string
      pages: number
      incoming: number
      inserted: number
      duplicates: number
    }[]
  }
  models: { model: string; prompt: string; count: number }[]
  sources: {
    name: string
    kind: string
    dataset: string
    license: string
    collect: number
    llm: number
    jobs: number
  }[]
  normalized: { accepted: number; needs_review: number; filtered: number }
  tokens: number
  publicData: PublicSummary | null
  benchmark: Benchmark | null
}

export const research = {
  run: (options: Options) =>
    client.post<Replay>('/studio/replay', options, { timeout: 35000 }).then((r) => r.data),
  quality: () => client.get<Quality>('/insight/quality').then((r) => r.data),
  reviews: (params: { kind?: Kind; state?: State; occupation?: string; offset: number; limit: number }) =>
    client.get<ReviewPage>('/insight/reviews', { params }).then((r) => r.data),
  save: (entry: Review, state: State) =>
    client.put('/insight/reviews', { key: entry.key, version: entry.version, state }).then((r) => r.data),
}
export const pct = (num: number, denom: number) => (denom ? Math.round((1000 * num) / denom) / 10 : 0)
export const fmt = (x: number) => x.toLocaleString('zh-CN')
export const methodNames: Record<Method, string> = {
  traditional: '传统规则',
  deepseek: 'DeepSeek',
  union: '规则与模型并集',
}
export const labels: Record<Kind, string> = {
  education: '学历冲突',
  experience: '经验冲突',
  skill: '技能待确认',
  cleaning: '清洗隔离',
}
export const states: Record<State, string> = {
  pending: '未复核',
  agree: '认可提取',
  reject: '不认可',
  unsure: '需核实',
}
