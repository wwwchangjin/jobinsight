export interface DatasetMeta {
  dataset_type: string
  is_demo: boolean
  sources?: string[]
}

export interface Health extends DatasetMeta {
  database?: string
  status: string
}

export interface JobSummary {
  experience_label?: string | null
  education_label?: string | null
  assessable: boolean
  monthly_mid?: number | null
  skill_count: number
  job_id: string
  source: string
  job_title: string | null
  company_name: string | null
  occupation_category: string | null
  city: string | null
  salary_raw: string | null
  detail_status: string
  education: string | null
  experience: string | null
  experience_years_min: number | null
  professional_skills: string[]
  extraction_status: string | null
  dataset_type: string
}

export interface JobDetail extends JobSummary {
  classroom_url?: string | null
  skill_evidence: (SkillRequirement & { mention: string; group: string })[]
  education_conflict: boolean
  experience_check?: { label: string; conflict: boolean; extracted: number | null }
  industry: string | null
  salary_min: number | null
  salary_max: number | null
  salary_period: string | null
  salary_months: number | null
  job_description: string | null
  quality_status: string
  model_requested: string | null
  model_response: string | null
  extracted_education: string | null
  education_normalized: string | null
  soft_skills: string[]
  certificates: string[]
  original_professional_skills: string[]
  original_soft_skills: string[]
  normalized_professional_skills: string[]
  normalized_soft_skills: string[]
  review_skills: Array<{
    original_skill: string
    normalized_skill: string
    skill_type: string
    skill_category: string
    quality_status: string
    reason: string
  }>
  description_source: string | null
  normalization_version: string | null
}

export interface JobList extends DatasetMeta {
  total: number
  items: JobSummary[]
}

export interface DistributionItem {
  label: string
  count: number
  sample_size?: number
  frequency_percent?: number
  skill_category?: string
  skill_type?: string
}
export interface Analytics<T> extends DatasetMeta {
  data: T
  sample_size?: number
}
export interface SkillCoverage {
  total_jobs: number
  full_jd: number
  normalized_jobs: number
  coverage_percent: number
}
export interface Overview {
  total_jobs: number
  full_jd: number
  list_only: number
  occupation_count: number
  average_salary: number | null
  extracted_jobs: number
}

export interface CareerSkillStatistic {
  skill: string
  category: 'professional' | 'soft' | 'other'
  job_count: number
  sample_size: number
  matched: boolean
}

export interface LearningPriority {
  skill: string
  reason: string
}
export interface LearningStep {
  step: number
  action: string
}

export interface AICareerAdvice {
  summary: string
  learning_priorities: LearningPriority[]
  learning_steps: LearningStep[]
  practice_project: string
}

export interface CareerAdviceData extends DatasetMeta {
  local_practice: {
    skill: string
    jobs: number
    review: boolean
    action: string
    deliverable: string
    check: string
  }[]
  learning_resources: Record<string, import('./insight').Resource[]>
  occupation: string
  sources: string[]
  sample_size: number
  user_skills: string[]
  matched_skills: string[]
  unmatched_required_skills: string[]
  skill_statistics: CareerSkillStatistic[]
  education_requirements: string[]
  experience_years_min_values: number[]
  certificate_requirements: string[]
  sample_warning: string | null
  ai_processing_allowed: boolean
  ai_advice_status: 'not_requested' | 'success' | 'unavailable' | 'failed'
  ai_advice: AICareerAdvice | null
  ai_model: string | null
  ai_usage: { prompt_tokens: number; completion_tokens: number; total_tokens: number } | null
  ai_error: string | null
}

export interface CareerAdviceResponse {
  success: boolean
  data: CareerAdviceData
}

export interface SkillRequirement {
  name: string
  canonicalKey: string
  type: string
  weight: number | null
}
export interface AssessmentJob {
  id: string
  title: string
  company: string | null
  city: string | null
  category: string | null
  industry: string | null
  detailStatus: string
  source: string
  skills: SkillRequirement[]
}
export interface SkillProfile {
  skills: string[]
}
export interface Assessment {
  inputSource?: 'resume'
  coverage?: number
  prioritySkills?: string[]
  id: string
  targetJob: AssessmentJob
  matchedSkills: string[]
  missingSkills: string[]
  inputSkills: string[]
  algorithmVersion: string
  explanation: string
  createdAt: string
}
export interface User {
  id: string
  email: string
  displayName: string
  gender?: string | null
  phoneMasked?: string | null
  createdAt?: string
  updatedAt?: string
}
export interface LoginUser {
  id: string
  email: string
  displayName: string
}
export interface LoginResponse {
  accessToken: string
  tokenType: string
  expiresIn: number
  user: LoginUser
}

export type TaskStatus = 'NOT_STARTED' | 'IN_PROGRESS' | 'COMPLETED'
export type PlanStatus = 'ACTIVE' | 'COMPLETED'
export interface PlanProgress {
  completedTasks: number
  totalTasks: number
  percent: number
}
export interface LearningTask {
  id: string
  title: string
  description: string
  skillName: string
  priority: 'HIGH' | 'MEDIUM' | 'LOW'
  estimatedHours: number
  recommendationBasis: string | null
  deliverable: string | null
  acceptanceCriteria: string | null
  resourceUrl: string | null
  resources?: import('./insight').Resource[]
  sortOrder: number
  status: TaskStatus
}
export interface CareerPlanSummary {
  localOnly?: boolean
  id: string
  assessmentId: string
  targetJob: { id: string; title: string; company: string | null }
  title: string
  generationSource: 'DEEPSEEK' | 'MOCK' | 'LOCAL'
  generatedAt: string
  status: PlanStatus
  progress: PlanProgress
}
export interface CareerPlan extends CareerPlanSummary {
  summary: string
  recommendationBasis: string | null
  revisionNumber: number
  phases: { id: string; title: string; description: string; sortOrder: number; tasks: LearningTask[] }[]
}
export interface PlanRevision {
  id: string
  revisionNumber: number
  mode: 'SELECTION' | 'FULL'
  feedback: string
  selectedText: string | null
  resultSummary: string
  generationSource: 'DEEPSEEK' | 'MOCK' | 'LOCAL'
  createdAt: string
}
export interface PlanRevisionHistory {
  items: PlanRevision[]
  total: number
  limit: number
  offset: number
}
export interface CareerPlanPage {
  items: CareerPlanSummary[]
  total: number
  limit: number
  offset: number
}
export interface TaskUpdate {
  task: Pick<LearningTask, 'id' | 'title' | 'status'>
  progress: PlanProgress
}

export interface UserProfile {
  educationLevel: string | null
  educationMajor: string | null
  experienceBand: string | null
  salaryBand: string | null
  preferredCities: string[]
  targetRoles: string[]
  preferredIndustries: string[]
  updatedAt: string | null
}
export interface UserProfilePayload {
  educationLevel: string | null
  educationMajor: string | null
  experienceBand: string | null
  salaryBand: string | null
  preferredCities: string[]
  targetRoles: string[]
  preferredIndustries: string[]
}
export type ExperienceType = 'CERTIFICATE' | 'INTERNSHIP' | 'PROJECT'
export interface UserExperience {
  id: string
  type: ExperienceType
  title: string
  organization: string | null
  roleTitle: string | null
  industry: string | null
  startDate: string | null
  endDate: string | null
  current: boolean
  description: string | null
  createdAt: string
  updatedAt: string
}
export interface UserExperiencePayload {
  type: ExperienceType
  title: string
  organization: string | null
  roleTitle: string | null
  industry: string | null
  startDate: string | null
  endDate: string | null
  current: boolean
  description: string | null
}
export interface EmbeddingRefresh {
  stored: number
  model: string
  updatedAt: string
}
export interface ProfileOption {
  value: string
  label: string
}
export interface CityOption {
  key: string
  label: string
  jobCount: number
}
export interface IndustryOption {
  key: string
  label: string
  jobCount: number
}
export interface RoleOption {
  key: string
  label: string
  jobCount: number
}
export interface ProfileOptions {
  educationLevels: ProfileOption[]
  majors: string[]
  experienceBands: ProfileOption[]
  salaryBands: ProfileOption[]
  cities: CityOption[]
  industries: IndustryOption[]
  roles: RoleOption[]
}
export interface AssessmentHistory {
  items: Assessment[]
  total: number
  limit: number
  offset: number
}

export interface Demand {
  total: number
  totalJobs: number
  jobsWithSkills: number
  jobsWithoutSkills: number
  jobSkillCount: number
  items: Array<{ name: string; canonicalKey: string; jobCount: number }>
}
