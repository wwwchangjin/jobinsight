export interface DatasetMeta {
  dataset_type: string
  is_demo: boolean
  sources?: string[]
}

export interface Health extends DatasetMeta { status: string }

export interface JobSummary {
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
  review_skills: Array<{ original_skill: string; normalized_skill: string; skill_type: string; skill_category: string; quality_status: string; reason: string }>
  description_source: string | null
  normalization_version: string | null
}

export interface JobList extends DatasetMeta {
  total: number
  items: JobSummary[]
}

export interface DistributionItem { label: string; count: number; sample_size?: number; frequency_percent?: number; skill_category?: string; skill_type?: string }
export interface Analytics<T> extends DatasetMeta { data: T; sample_size?: number }
export interface SkillCoverage { total_jobs: number; full_jd: number; normalized_jobs: number; coverage_percent: number }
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

export interface LearningPriority { skill: string; reason: string }
export interface LearningStep { step: number; action: string }

export interface AICareerAdvice {
  summary: string
  learning_priorities: LearningPriority[]
  learning_steps: LearningStep[]
  practice_project: string
}

export interface CareerAdviceData extends DatasetMeta {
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

export interface CareerAdviceResponse { success: boolean; data: CareerAdviceData }
