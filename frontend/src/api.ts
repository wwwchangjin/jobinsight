import axios from 'axios'
import type {
  Analytics,
  CareerAdviceResponse,
  DistributionItem,
  Health,
  JobDetail,
  JobList,
  Overview,
  SkillCoverage,
} from './types'

const client = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000/api',
  timeout: 12000,
})

export const api = {
  health: () => client.get<Health>('/health').then((response) => response.data),
  jobs: (params?: { search?: string; occupation?: string; limit?: number; offset?: number }) =>
    client.get<JobList>('/jobs', { params }).then((response) => response.data),
  job: (jobId: string) =>
    client.get<JobDetail>(`/jobs/${encodeURIComponent(jobId)}`).then((response) => response.data),
  overview: () => client.get<Analytics<Overview>>('/analytics/overview').then((response) => response.data),
  skills: (params?: { occupation?: string; skill_type?: 'professional' | 'soft'; limit?: number }) => client.get<Analytics<DistributionItem[]>>('/analytics/skills', { params }).then((response) => response.data),
  skillCategories: (occupation?: string) => client.get<Analytics<DistributionItem[]>>('/analytics/skill-categories', { params: { occupation: occupation || undefined } }).then((response) => response.data),
  skillCoverage: () => client.get<Analytics<SkillCoverage>>('/analytics/skill-coverage').then((response) => response.data),
  skillsByOccupation: () => client.get<Analytics<Array<{ occupation: string; sample_size: number; skills: DistributionItem[] }>>>('/analytics/skills-by-occupation').then((response) => response.data),
  education: () => client.get<Analytics<DistributionItem[]>>('/analytics/education').then((response) => response.data),
  experience: () => client.get<Analytics<DistributionItem[]>>('/analytics/experience').then((response) => response.data),
  occupations: () => client.get<Analytics<DistributionItem[]>>('/analytics/occupations').then((response) => response.data),
  careerAdvice: (payload: { occupation: string; user_skills: string[]; generate_ai_advice: boolean }) =>
    client.post<CareerAdviceResponse>('/career/advice', payload, { timeout: 90000 }).then((response) => response.data),
}
