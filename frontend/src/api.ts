import axios from 'axios'
import { browserAdapter, browserMode } from './browserApi'
import type {
  Demand,
  AssessmentJob,
  Assessment,
  AssessmentHistory,
  CareerPlan,
  CareerPlanPage,
  PlanRevisionHistory,
  LoginResponse,
  SkillProfile,
  TaskStatus,
  TaskUpdate,
  User,
  UserProfile,
  UserProfilePayload,
  ProfileOptions,
  UserExperience,
  UserExperiencePayload,
  EmbeddingRefresh,
  Analytics,
  CareerAdviceResponse,
  DistributionItem,
  Health,
  JobDetail,
  JobList,
  Overview,
  SkillCoverage,
} from './types'

import { clearToken, getToken } from './tokenStorage'

const planningTimeoutMs = 95000
export const client = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || '/api',
  ...(browserMode ? { adapter: browserAdapter, baseURL: '/api' } : {}),
  timeout: 12000,
})

client.interceptors.request.use((config) => {
  const token = getToken()
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

client.interceptors.response.use(
  (response) => response,
  (error) => {
    const isLoginAttempt = String(error?.config?.url ?? '').includes('/auth/login')
    if (error?.response?.status === 401 && !isLoginAttempt) {
      clearToken()
      window.dispatchEvent(new Event('jobinsight:unauthorized'))
    }
    return Promise.reject(error)
  },
)

export const api = {
  removalPreview: (scope: 'plan' | 'assessment', id: string) =>
    client
      .get<{
        assessments: number
        plans: number
        revisions: number
        token: string
      }>('/career-records/' + scope + '/' + encodeURIComponent(id) + '/removal')
      .then((r) => r.data),
  removeRecord: (scope: 'plan' | 'assessment', id: string, token: string) =>
    client.delete('/career-records/' + scope + '/' + encodeURIComponent(id), {
      headers: { 'If-Match': '"' + token + '"' },
    }),
  health: () => client.get<Health>('/health').then((response) => response.data),
  jobs: (
    params?: {
      city?: string
      education?: string
      assessable?: boolean
      full_only?: boolean
      origin?: string
      skill?: string
      entry?: boolean
      sort?: string
      hybrid?: boolean
      search?: string
      occupation?: string
      limit?: number
      offset?: number
    },
    signal?: AbortSignal,
  ) =>
    client.get<JobList>('/jobs', { params, signal, timeout: 20000 }).then(({ data, headers }) => ({
      ...data,
      searchMode: String(headers['x-search-mode'] || 'keyword'),
    })),
  job: (jobId: string, source?: string) =>
    client
      .get<JobDetail>(`/jobs/${encodeURIComponent(jobId)}`, { params: { source } })
      .then((response) => response.data),
  overview: () => client.get<Analytics<Overview>>('/analytics/overview').then((response) => response.data),
  skills: (params?: { occupation?: string; skill_type?: 'professional' | 'soft'; limit?: number }) =>
    client.get<Analytics<DistributionItem[]>>('/analytics/skills', { params }).then((response) => response.data),
  skillCategories: (occupation?: string) =>
    client
      .get<
        Analytics<DistributionItem[]>
      >('/analytics/skill-categories', { params: { occupation: occupation || undefined } })
      .then((response) => response.data),
  skillCoverage: () =>
    client.get<Analytics<SkillCoverage>>('/analytics/skill-coverage').then((response) => response.data),
  skillsByOccupation: () =>
    client
      .get<
        Analytics<Array<{ occupation: string; sample_size: number; skills: DistributionItem[] }>>
      >('/analytics/skills-by-occupation')
      .then((response) => response.data),
  education: () =>
    client.get<Analytics<DistributionItem[]>>('/analytics/education').then((response) => response.data),
  experience: () =>
    client.get<Analytics<DistributionItem[]>>('/analytics/experience').then((response) => response.data),
  occupations: () =>
    client.get<Analytics<DistributionItem[]>>('/analytics/occupations').then((response) => response.data),
  careerAdvice: (payload: { occupation: string; user_skills: string[]; generate_ai_advice: boolean }, key = '') =>
    client
      .post<CareerAdviceResponse>('/career/advice', payload, {
        timeout: 90000,
        headers: key ? { 'X-DeepSeek-API-Key': key } : {},
      })
      .then((response) => response.data),
  assessmentJobs: () => client.get<AssessmentJob[]>('/assessment-jobs').then((r) => r.data),
  demand: () => client.get<Demand>('/analytics/skill-demand').then((r) => r.data),
  profile: () => client.get<SkillProfile>('/profile/skills').then((r) => r.data),
  saveProfile: (skills: string[]) => client.put<SkillProfile>('/profile/skills', { skills }).then((r) => r.data),
  assess: (jobId: string, source: string) =>
    client.post<Assessment>('/assessments', { jobId, source }).then((r) => r.data),
  assessment: (id: string) =>
    client.get<Assessment>(`/assessments/${encodeURIComponent(id)}`).then((r) => r.data),
  history: (offset = 0) =>
    client.get<AssessmentHistory>('/assessments/history', { params: { limit: 20, offset } }).then((r) => r.data),

  createPlan: (assessmentId: string, apiKey: string) =>
    client
      .post<CareerPlan>(
        '/career-plans',
        { assessmentId },
        {
          timeout: planningTimeoutMs,
          headers: { 'X-DeepSeek-API-Key': apiKey },
        },
      )
      .then((r) => r.data),
  careerPlans: (limit: number, offset: number) =>
    client.get<CareerPlanPage>('/career-plans', { params: { limit, offset } }).then((r) => r.data),
  planRevisions: (id: string, limit = 20, offset = 0) =>
    client
      .get<PlanRevisionHistory>(`/career-plans/${encodeURIComponent(id)}/revisions`, {
        params: { limit, offset },
      })
      .then((response) => response.data),
  careerPlan: (id: string) =>
    client.get<CareerPlan>(`/career-plans/${encodeURIComponent(id)}`).then((r) => r.data),
  reviseCareerPlan: (
    id: string,
    payload: { mode: 'SELECTION' | 'FULL'; selectedText: string | null; feedback: string },
    apiKey: string,
  ) =>
    client
      .post<CareerPlan>(`/career-plans/${encodeURIComponent(id)}/revision`, payload, {
        timeout: planningTimeoutMs,
        headers: { 'X-DeepSeek-API-Key': apiKey },
      })
      .then((r) => r.data),
  updateLearningTask: (id: string, status: TaskStatus) =>
    client.patch<TaskUpdate>(`/learning-tasks/${encodeURIComponent(id)}`, { status }).then((r) => r.data),

  auth: {
    register: (payload: { email: string; displayName: string; password: string }) =>
      client.post<User>('/auth/register', payload).then((r) => r.data),
    login: (payload: { email: string; password: string }) =>
      client.post<LoginResponse>('/auth/login', payload).then((r) => r.data),
    logout: () => client.post('/auth/logout').then(() => undefined),
  },
  me: () => client.get<User>('/users/me').then((r) => r.data),
  updateMe: (payload: { displayName: string; gender?: string | null; phone?: string | null }) =>
    client.put<User>('/users/me', payload).then((r) => r.data),
  userProfile: () => client.get<UserProfile>('/profile').then((r) => r.data),
  profileOptions: () => client.get<ProfileOptions>('/profile/options').then((r) => r.data),
  saveUserProfile: (payload: UserProfilePayload) =>
    client.put<UserProfile>('/profile', payload).then((r) => r.data),

  experiences: () => client.get<UserExperience[]>('/profile/experiences').then((r) => r.data),
  createExperience: (payload: UserExperiencePayload) =>
    client.post<UserExperience>('/profile/experiences', payload).then((r) => r.data),
  updateExperience: (id: string, payload: UserExperiencePayload) =>
    client.put<UserExperience>(`/profile/experiences/${encodeURIComponent(id)}`, payload).then((r) => r.data),
  deleteExperience: (id: string) =>
    client.delete(`/profile/experiences/${encodeURIComponent(id)}`).then(() => undefined),
  refreshEmbeddings: () =>
    client.post<EmbeddingRefresh>('/profile/embeddings/refresh', {}, { timeout: 30000 }).then((r) => r.data),
}

export function apiError(error: unknown): string {
  if (!axios.isAxiosError(error)) return '操作失败，请稍后重试。'
  const code = error.response?.data?.error
  const messages: Record<string, string> = {
    ai_api_key: '请先在右上角的 AI 设置中填写自己的 DeepSeek 密钥。',
    ai_provider_401: 'DeepSeek 未接受该密钥，请在 AI 设置中重新填写。',
    ai_provider_402: 'DeepSeek 账户余额不足，请检查个人账户。',
    ai_provider_429: 'DeepSeek 请求繁忙，请稍后再试。',
    ai_private_data: '请先移除输入中的联系方式或密钥。',
    ai_network: '暂时无法连接 AI 服务，本地分析仍可使用。',
    ai_feed: '暂时无法读取公开招聘数据，请稍后重试或切换到课堂岗位库。',
    ai_provider_response: '模型返回格式异常，请调整输入再试。',
    ai_size: '输入过长，请精简后再试。',
    ai_quota_keyMinute: '本密钥每分钟可用 6 次，请下一分钟再试。',
    ai_quota_keyDay: '本密钥今日 60 次额度已用完。',
    ai_quota_ipMinute: '当前网络请求过于频繁，请下一分钟再试。',
    ai_quota_ipDay: '当前网络的每日额度已用完。',
    ai_quota_siteDay: '本站今日 AI 额度已用完。',
    ai_quota_siteMonth: '本站本月 AI 额度已用完。',
    table_too_large: '岗位表最大 512 KB，可以拆成多个小文件。',
    table_rows: '一次最多导入 100 条岗位，请缩小范围再试。',
    table_header: '未找到岗位名称与岗位要求，或表头重复。可以下载模板核对。',
    invalid_table: '无法读取岗位表，请检查 CSV 表头和编码或 JSON 数组格式。',
    invalid_priority: '学习目标与岗位技能不一致。请返回核对页重新匹配。',
    records_changed: '关联记录已更新。请关闭窗口，刷新后重新确认。',
    invalid_target: '请检查岗位名称、技能和要求。请勿填写联系方式或网址。',
    file_too_large: '文件不能超过 8 MB。可以只粘贴简历中的技能和项目经历。',
    unsupported_format: '请使用 PDF、DOCX、TXT、MD 或常用图片格式。旧版 DOC 请先另存为 DOCX。',
    empty_resume: '没有读取到文字。请换清晰的文件，或粘贴文字。',
    image_limit: '图片超过 1600 万像素，请缩小后重试。',
    page_limit: '请选取简历的主要内容，最多支持 8 页 PDF。',
    scan_limit: '扫描件最多支持 4 页。可分段粘贴主要内容。',
    text_limit: '简历内容超过 8 万字符，请缩短后重试。',
    invalid_document: '无法读取文件。请确认文件格式正确、没有加密，或直接粘贴文字。',
    parser_unavailable: '服务缺少文档解析依赖，请先粘贴文字。',
    parse_timeout: '文档识别超时，请减少页数或直接粘贴文字。',
    ocr_unavailable: '当前设备无法使用 Windows 文字识别。可改用含文字层的 PDF、DOCX 或直接粘贴文字。',
    parser_busy: '当前有其他文件正在处理，请稍后重试。',
    no_evidence: '所选岗位缺少有效技能依据，请换一个岗位。',
    api_unavailable: '没有连接到 JobInsight 后端，请检查启动地址和开发代理端口。',
    studio_busy: '已有采集实验在运行，请稍后重试。',
    studio_unavailable: '请检查本机回环网络与合成样本是否可用。',
    agent_local_only: 'Agent 采集仅允许在运行服务的本机访问。',
    agent_no_key: '未配置服务端 DeepSeek 密钥，可切换到规则实验。',
    agent_no_batches: '当前没有可用的本地 BOSS 批次。',
    agent_public_scope: '当前环境未开放公开首页采集，请使用本地导出或合成岗位。',
    deepseek_api_key_required: '请在当前标签页填写并保存个人 DeepSeek 密钥。',
  }
  if (typeof code === 'string' && Object.hasOwn(messages, code)) return messages[code]
  if (code === 'ai_not_configured') return '尚未配置千问向量服务。档案仍可正常使用。'
  if (code === 'source_restricted') return '此岗位来源未授权第三方模型处理，无法生成或修订计划。'
  if (code === 'ambiguous_selection') return '请选中一段只出现一次的文字。'
  if (code === 'invalid_api_key_format') return '请检查密钥格式。'
  switch (error.response?.status) {
    case 400:
      return '请求参数不正确，请检查输入。'
    case 401:
      return '请重新登录，或检查邮箱和密码。'
    case 403:
      return '当前操作没有访问权限。'
    case 404:
      return '未找到对应记录。'
    case 405:
      return '接口请求方式不匹配，请检查前后端版本。'
    case 409:
      return '记录已更新，请刷新后重试。'
    case 422:
      return '请检查必填内容、长度和日期范围。'
    case 429:
      return '请求过于频繁，请稍后重试。'
    case 502:
      return '模型未返回有效结果，请检查密钥或稍后重试。'
    case 504:
      return '模型响应超时，请稍后重试。'
    default:
      return '服务暂不可用，请稍后重试。'
  }
}

export function planningError(error: unknown, conflictMessage: string): string {
  return axios.isAxiosError(error) && error.response?.data?.error === 'conflict'
    ? conflictMessage
    : apiError(error)
}
