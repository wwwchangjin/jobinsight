<script setup lang="ts">
import { requireAI } from '../aiSession'
import { browserMode } from '../browserApi'
import { insight } from '../insight'
import RemoveRecord from '../components/RemoveRecord.vue'
import ResourceLinks from '../components/ResourceLinks.vue'
import { computed, nextTick, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { api, apiError, planningError } from '../api'
import { authState } from '../auth'
import { getPlanningKey, removePlanningKey, savePlanningKey } from '../planningKeyStorage'
import { applyTaskUpdate, taskActions } from '../planningModel.js'
import { isCurrentHistory, revisionPayload, selectedPlanText } from '../planningRevision.js'
import type { Assessment, CareerPlan, CareerPlanSummary, PlanRevision, TaskStatus } from '../types'

const route = useRoute()
const router = useRouter()
const pageSize = 20
const offset = ref(0)
const plans = ref<CareerPlanSummary[]>([])
const total = ref(0)
const plan = ref<CareerPlan | null>(null)
const assessment = ref<Assessment | null>(null)
const weeklyHours = ref(6)
const deepSeekApiKey = ref('')
const savedApiKey = ref('')
const editingApiKey = ref(false)
const keyError = ref('')
const listLoading = ref(false)
const detailLoading = ref(false)
const assessmentLoading = ref(false)
const creating = ref(false)
const updating = ref<string | null>(null)
const listError = ref('')
const detailError = ref('')
const assessmentError = ref('')
const createError = ref('')
const taskError = ref('')
const revisionDialogOpen = ref(false)
const revisionMode = ref<'SELECTION' | 'FULL'>('SELECTION')
const selectedText = ref('')
const revisionFeedback = ref('')
const revising = ref(false)
const revisionError = ref('')
const revisionDialog = ref<HTMLDialogElement | null>(null)
const revisionResult = ref('')
const removalMessage = ref('')
const history = ref<PlanRevision[]>([])
const historyLoading = ref(false)
const historyError = ref('')
const historyOffset = ref(0)
const historyTotal = ref(0)
let historyRequest = 0
let listRequest = 0
let detailRequest = 0
let assessmentRequest = 0

const selected = computed(() => (typeof route.query.planId === 'string' ? route.query.planId : ''))
const assessmentId = computed(() =>
  typeof route.query.assessmentId === 'string' ? route.query.assessmentId : '',
)
const userId = computed(() => authState.user?.id ?? '')
const statusLabels: Record<TaskStatus, string> = {
  NOT_STARTED: '未开始',
  IN_PROGRESS: '进行中',
  COMPLETED: '已完成',
}

function planLink(id: string) {
  return { name: 'plans', query: { planId: id } }
}

function saveApiKey() {
  keyError.value = ''
  if (!deepSeekApiKey.value.trim()) {
    keyError.value = '请输入 DeepSeek 密钥。'
    return
  }
  if (/^(?:export\s+)?[A-Z_][A-Z0-9_]*\s*=/i.test(deepSeekApiKey.value.trim())) {
    keyError.value = '只需粘贴密钥值，请去掉变量名和等号。'
    return
  }
  try {
    savePlanningKey(userId.value, deepSeekApiKey.value)
    savedApiKey.value = deepSeekApiKey.value.trim()
    deepSeekApiKey.value = ''
    editingApiKey.value = false
    createError.value = ''
  } catch {
    keyError.value = '无法保存密钥，请检查浏览器存储权限。'
  }
}

function forgetApiKey() {
  try {
    removePlanningKey(userId.value)
    savedApiKey.value = ''
    cancelKeyChange()
  } catch {
    keyError.value = '无法移除密钥，请检查浏览器存储权限。'
  }
}

function cancelKeyChange() {
  deepSeekApiKey.value = ''
  keyError.value = ''
  editingApiKey.value = false
}

async function loadPlans() {
  const request = ++listRequest
  listLoading.value = true
  listError.value = ''
  try {
    const page = await api.careerPlans(pageSize, offset.value)
    if (request === listRequest) {
      plans.value = page.items
      total.value = page.total
    }
  } catch (error) {
    if (request === listRequest) {
      plans.value = []
      total.value = 0
      listError.value = apiError(error)
    }
  } finally {
    if (request === listRequest) listLoading.value = false
  }
}

async function planRemoved(id: string) {
  if (selected.value === id) {
    plan.value = null
    await router.replace({ name: 'plans' })
    removalMessage.value = '已删除计划及其修订记录。'
  }
  if (offset.value && plans.value.length === 1 && plans.value[0].id === id) offset.value -= pageSize
  else await loadPlans()
}

async function loadPlan(id: string) {
  if (id) removalMessage.value = ''
  const request = ++detailRequest
  plan.value = null
  detailError.value = ''
  taskError.value = ''
  closeRevision()
  historyOffset.value = 0
  void loadHistory(id)
  detailLoading.value = Boolean(id)
  if (!id) return
  try {
    const loaded = await api.careerPlan(id)
    if (request === detailRequest) plan.value = loaded
  } catch (error) {
    if (request === detailRequest) detailError.value = apiError(error)
  } finally {
    if (request === detailRequest) detailLoading.value = false
  }
}

async function loadHistory(id = selected.value) {
  const request = ++historyRequest
  history.value = []
  historyTotal.value = 0
  historyError.value = ''
  historyLoading.value = Boolean(id)
  if (!id) return
  try {
    const page = await api.planRevisions(id, pageSize, historyOffset.value)
    if (isCurrentHistory(request, historyRequest, id, selected.value)) {
      history.value = page.items
      historyTotal.value = page.total
    }
  } catch (error) {
    if (isCurrentHistory(request, historyRequest, id, selected.value)) historyError.value = apiError(error)
  } finally {
    if (isCurrentHistory(request, historyRequest, id, selected.value)) historyLoading.value = false
  }
}

async function loadAssessment(id: string) {
  const request = ++assessmentRequest
  assessment.value = null
  assessmentError.value = ''
  createError.value = ''
  assessmentLoading.value = Boolean(id)
  if (!id) return
  try {
    const loaded = await api.assessment(id)
    if (request === assessmentRequest) assessment.value = loaded
  } catch (error) {
    if (request === assessmentRequest) assessmentError.value = apiError(error)
  } finally {
    if (request === assessmentRequest) assessmentLoading.value = false
  }
}

async function createPlan(local = false) {
  const input = assessment.value
  if (!input || creating.value) return
  if (browserMode && !local && !requireAI()) return
  const apiKey = browserMode ? 'browser' : savedApiKey.value
  if (!local && !apiKey) {
    createError.value = '请展开上方的密钥设置，保存个人 DeepSeek 密钥。'
    return
  }
  creating.value = true
  createError.value = ''
  try {
    const created = local
      ? await insight.localPlan(input.id, weeklyHours.value)
      : await api.createPlan(input.id, apiKey)
    if (assessmentId.value === input.id) await router.replace(planLink(created.id))
    if (offset.value === 0) await loadPlans()
    else offset.value = 0
  } catch (error) {
    if (assessmentId.value === input.id) {
      createError.value = planningError(error, '当前评估暂不可用于生成计划。')
    }
  } finally {
    creating.value = false
  }
}

async function updateTask(id: string, status: TaskStatus) {
  const planId = plan.value?.id
  if (!planId || updating.value || revising.value) return
  updating.value = id
  taskError.value = ''
  try {
    const update = await api.updateLearningTask(id, status)
    if (plan.value?.id === planId) plan.value = applyTaskUpdate(plan.value, update)
    await loadPlans()
  } catch (error) {
    if (selected.value === planId) {
      taskError.value = planningError(error, '任务状态已变更，请重新加载计划。')
    }
  } finally {
    updating.value = null
  }
}

async function beginRevision(text = selectedPlanText(window.getSelection())) {
  if (plan.value?.localOnly || revising.value || updating.value) return
  selectedText.value = text
  revisionMode.value = text ? 'SELECTION' : 'FULL'
  revisionFeedback.value = ''
  revisionError.value = ''
  revisionResult.value = ''
  revisionDialogOpen.value = true
  await nextTick()
  revisionDialog.value?.showModal()
}

function capturePlanSelection() {
  const text = selectedPlanText(window.getSelection())
  if (text) void beginRevision(text)
}

function closeRevision() {
  if (revising.value) return
  revisionDialog.value?.close()
  revisionDialogOpen.value = false
}

async function submitRevision() {
  const current = plan.value
  if (!current || revising.value) return
  if (browserMode && !requireAI()) return
  const apiKey = browserMode ? 'browser' : savedApiKey.value
  if (!apiKey) {
    revisionError.value = '请先在页面顶部保存 DeepSeek 密钥。'
    return
  }
  revising.value = true
  revisionError.value = ''
  revisionResult.value = ''
  try {
    const payload = revisionPayload(revisionMode.value, selectedText.value, revisionFeedback.value)
    const revised = await api.reviseCareerPlan(current.id, payload, apiKey)
    if (plan.value?.id === current.id) {
      plan.value = revised
      historyOffset.value = 0
      await loadHistory(current.id)
    }
    revisionResult.value =
      payload.mode === 'SELECTION'
        ? '所选段落已修改并保存，请关闭窗口查看。'
        : '新计划已保存，可以继续提出修改意见。'
    revisionFeedback.value = ''
    selectedText.value = ''
    revisionMode.value = 'FULL'
    await loadPlans()
  } catch (error) {
    revisionError.value = planningError(error, '计划已更新，请重新加载后再试。')
  } finally {
    revising.value = false
  }
}

watch(
  userId,
  (id) => {
    closeRevision()
    savedApiKey.value = getPlanningKey(id)
    deepSeekApiKey.value = ''
    editingApiKey.value = false
    keyError.value = ''
  },
  { immediate: true },
)
watch(historyOffset, () => loadHistory())
watch(offset, loadPlans, { immediate: true })
watch(selected, loadPlan, { immediate: true })
watch(assessmentId, loadAssessment, { immediate: true })
</script>

<template>
  <section class="page planning-page">
    <header class="page-heading">
      <div>
        <h1>学习计划</h1>
        <p>根据岗位评估制定分阶段练习，跟踪任务进度。</p>
      </div>
    </header>

    <details v-if="!browserMode" class="panel planning-panel api-key-panel">
      <summary>可选 · DeepSeek 密钥与数据使用说明{{ savedApiKey ? '（已设置）' : '' }}</summary>
      <p class="muted key-privacy-note">
        密钥在当前标签页按账号保存，本站脚本可读取。生成和修改计划时会交给后端调用 DeepSeek，可能产生费用。
      </p>
      <form v-if="!savedApiKey || editingApiKey" @submit.prevent="saveApiKey">
        <label class="api-key-field">
          <span>{{ savedApiKey ? '新密钥' : '个人密钥' }}</span>
          <input
            v-model="deepSeekApiKey"
            type="password"
            name="deepseek-api-key"
            autocomplete="off"
            autocapitalize="none"
            spellcheck="false"
            :disabled="creating"
            maxlength="512"
            required
          />
        </label>
        <div class="planning-actions">
          <button class="planning-button" type="submit" :disabled="creating">保存密钥</button>
          <button
            v-if="savedApiKey"
            class="planning-button"
            type="button"
            :disabled="creating"
            @click="cancelKeyChange"
          >
            取消
          </button>
        </div>
      </form>
      <div v-else class="planning-actions">
        <span role="status">已设置密钥。</span>
        <button class="planning-button" type="button" :disabled="creating" @click="editingApiKey = true">
          更换密钥
        </button>
        <button class="planning-button" type="button" :disabled="creating" @click="forgetApiKey">移除密钥</button>
      </div>
      <p v-if="keyError" class="planning-error" role="alert">{{ keyError }}</p>
    </details>

    <section
      v-if="assessmentId"
      class="panel planning-panel assessment-entry"
      :aria-busy="assessmentLoading || creating"
    >
      <div>
        <h2>生成学习计划</h2>
        <p v-if="browserMode" class="muted">本地计划免费。AI 生成和修订会发送技能清单、计划和修改意见，按个人密钥计费。关闭标签页后记录清除。</p>
        <p v-else-if="assessment?.targetJob.source === 'personal_target'" class="muted">
          自定义岗位只在本地制定计划。岗位正文和简历原件不会写入计划，也不会发送给模型。
        </p>
        <p v-else class="muted">
          本地计划使用岗位需求和评估结果，无需密钥。选择 AI 生成或修订时会向 DeepSeek
          发送岗位名称、评估结果和最新保存的技能、教育、偏好及最近 30 条经历（说明各限 1200
          字）。请先核对<RouterLink class="planning-link" to="/profile">个人档案</RouterLink>。
        </p>
        <p v-if="assessmentLoading" role="status">正在读取评估…</p>
        <p v-else-if="assessmentError" class="planning-error" role="alert">{{ assessmentError }}</p>
        <p v-else-if="assessment">
          {{ assessment.targetJob.title }} · {{ assessment.missingSkills.length }}
          项未匹配技能
          <span v-if="assessment.prioritySkills?.length" class="priority-line"
            >优先练习　{{ assessment.prioritySkills.join(' → ') }}</span
          >
        </p>
        <p v-if="createError" class="planning-error" role="alert">{{ createError }}</p>
      </div>
      <div v-if="assessment" class="planning-actions">
        <label class="weekly"
          >本地计划每周
          <select v-model.number="weeklyHours" :disabled="creating">
            <option v-for="n in [3, 4, 6, 8, 10, 12, 16]" :key="n" :value="n">{{ n }} 小时</option>
          </select>
        </label>
        <button class="planning-button filled" type="button" :disabled="creating" @click="createPlan(true)">
          {{ creating ? '生成中…' : '生成本地计划' }}
        </button>
        <button
          v-if="assessment.targetJob.source !== 'personal_target'"
          class="planning-button"
          type="button"
          :disabled="creating"
          @click="createPlan(false)"
        >
          用 DeepSeek 生成
        </button>
      </div>
      <RouterLink v-else-if="assessmentError" class="planning-link" to="/assessments">查看评估</RouterLink>
    </section>

    <div class="planning-layout">
      <aside class="panel planning-panel" :aria-busy="listLoading">
        <h2>我的计划</h2>
        <p v-if="removalMessage" role="status">{{ removalMessage }}</p>
        <p v-if="listLoading" role="status">正在加载…</p>
        <template v-else-if="listError">
          <p class="planning-error" role="alert">{{ listError }}</p>
          <button class="planning-button" type="button" @click="loadPlans">重试</button>
        </template>
        <p v-else-if="!plans.length" class="muted">{{ offset ? '本页暂无计划。' : '暂未保存计划。' }}</p>
        <ul v-else class="saved-plans">
          <li v-for="item in plans" :key="item.id">
            <RouterLink
              :to="planLink(item.id)"
              :class="{ selected: selected === item.id }"
              :aria-current="selected === item.id ? 'page' : undefined"
            >
              <strong>{{ item.title }}</strong>
              <span>{{ item.targetJob.title }} · {{ item.progress.percent }}%</span>
            </RouterLink>
          </li>
        </ul>
        <div v-if="offset || total > pageSize" class="planning-actions">
          <button
            class="planning-button"
            type="button"
            :disabled="listLoading || offset === 0"
            @click="offset -= pageSize"
          >
            上一页
          </button>
          <button
            class="planning-button"
            type="button"
            :disabled="listLoading || offset + pageSize >= total"
            @click="offset += pageSize"
          >
            下一页
          </button>
        </div>
      </aside>

      <section class="panel planning-panel" :aria-busy="detailLoading">
        <p v-if="detailLoading" role="status">正在读取计划…</p>
        <template v-else-if="detailError">
          <p class="planning-error" role="alert">{{ detailError }}</p>
          <button class="planning-button" type="button" @click="loadPlan(selected)">重新加载计划</button>
        </template>
        <template v-else-if="plan">
          <div class="plan-source">
            <span
              >{{ plan.targetJob.title
              }}<template v-if="plan.targetJob.company"> · {{ plan.targetJob.company }}</template></span
            >
            <span>{{
              plan.generationSource === 'LOCAL'
                ? '本地练习计划'
                : plan.generationSource === 'MOCK'
                  ? '模拟计划'
                  : '由 DeepSeek 生成'
            }}</span>
            <RemoveRecord
              :key="plan.id"
              scope="plan"
              :record-id="plan.id"
              :title="plan.title"
              :disabled="Boolean(updating) || revising"
              @removed="planRemoved"
            />
          </div>
          <h2 class="plan-title" data-plan-text @mouseup="capturePlanSelection">{{ plan.title }}</h2>
          <p class="plan-summary" data-plan-text @mouseup="capturePlanSelection">{{ plan.summary }}</p>
          <details class="recommendation-basis">
            <summary>推荐依据</summary>
            <p>{{ plan.recommendationBasis || '暂无推荐依据。' }}</p>
          </details>
          <div v-if="!plan.localOnly" class="planning-actions revision-actions">
            <button
              class="planning-button"
              type="button"
              :disabled="revising || Boolean(updating)"
              @click="beginRevision()"
            >
              用 AI 修订
            </button>
            <span class="muted">选中标题、摘要或任务中的一段文字可局部修订。</span>
          </div>
          <div class="plan-progress" aria-live="polite">
            <span
              ><strong>{{ plan.progress.completedTasks }} / {{ plan.progress.totalTasks }} 项任务已完成</strong> ·
              {{ plan.progress.percent }}%</span
            >
            <progress :value="plan.progress.percent" max="100" aria-label="完成进度" />
          </div>
          <p v-if="taskError" class="planning-error" role="alert">{{ taskError }}</p>
          <button v-if="taskError" class="planning-button" type="button" @click="loadPlan(selected)">
            重新加载计划
          </button>
          <p v-if="!plan.phases.length" class="muted">当前计划暂无任务。</p>
          <section v-for="phase in plan.phases" :key="phase.id" class="plan-phase">
            <h3>{{ phase.title }}</h3>
            <p class="muted">{{ phase.description }}</p>
            <ol>
              <li v-for="task in phase.tasks" :key="task.id" :value="task.sortOrder">
                <div class="task-heading">
                  <h4 data-plan-text @mouseup="capturePlanSelection">{{ task.title }}</h4>
                  <span class="task-status" :class="{ done: task.status === 'COMPLETED' }">{{
                    statusLabels[task.status]
                  }}</span>
                </div>
                <p data-plan-text @mouseup="capturePlanSelection">{{ task.description }}</p>
                <dl>
                  <dt>推荐理由</dt>
                  <dd>{{ task.recommendationBasis || '暂无推荐理由。' }}</dd>
                  <dt>交付成果</dt>
                  <dd data-plan-text @mouseup="capturePlanSelection">
                    {{ task.deliverable || '暂无交付要求。' }}
                  </dd>
                  <dt>验收标准</dt>
                  <dd data-plan-text @mouseup="capturePlanSelection">
                    {{ task.acceptanceCriteria || '暂无验收标准。' }}
                  </dd>
                  <dt>技能</dt>
                  <dd>{{ task.skillName }}</dd>
                  <dt>优先级</dt>
                  <dd>{{ { HIGH: '高', MEDIUM: '中', LOW: '低' }[task.priority] }}</dd>
                  <dt>预计用时</dt>
                  <dd>{{ task.estimatedHours }} 小时</dd>
                </dl>
                <ResourceLinks :items="task.resources" />
                <div class="planning-actions">
                  <button
                    v-for="action in taskActions(task.status)"
                    :key="action.status"
                    class="planning-button"
                    type="button"
                    :disabled="Boolean(updating)"
                    @click="updateTask(task.id, action.status)"
                  >
                    {{ action.label }}
                  </button>
                  <span v-if="updating === task.id" role="status">保存中…</span>
                </div>
              </li>
            </ol>
          </section>
          <section
            v-if="!plan.localOnly"
            class="revision-history"
            :aria-busy="historyLoading"
            aria-labelledby="history-heading"
          >
            <h3 id="history-heading">修订记录</h3>
            <p v-if="historyLoading" role="status">正在读取修订记录…</p>
            <template v-else-if="historyError">
              <p class="planning-error" role="alert">{{ historyError }}</p>
              <button class="planning-button" type="button" @click="loadHistory()">重试</button>
            </template>
            <p v-else-if="!history.length" class="muted">暂无修订记录。</p>
            <ol v-else class="revision-history-list">
              <li v-for="entry in history" :key="entry.id">
                <p>
                  <strong>{{ entry.mode === 'FULL' ? '整体重生成' : '局部修订' }}</strong> ·
                  <time :datetime="entry.createdAt">{{ new Date(entry.createdAt).toLocaleString() }}</time>
                  <span v-if="entry.generationSource === 'MOCK'"> · 模拟验证</span>
                </p>
                <blockquote v-if="entry.selectedText">{{ entry.selectedText }}</blockquote>
                <p><strong>修改意见</strong><br />{{ entry.feedback }}</p>
                <p><strong>修订结果</strong><br />{{ entry.resultSummary }}</p>
              </li>
            </ol>
            <div v-if="historyOffset || historyTotal > pageSize" class="planning-actions">
              <button
                class="planning-button"
                type="button"
                :disabled="historyLoading || historyOffset === 0"
                @click="historyOffset -= pageSize"
              >
                较新记录
              </button>
              <button
                class="planning-button"
                type="button"
                :disabled="historyLoading || historyOffset + pageSize >= historyTotal"
                @click="historyOffset += pageSize"
              >
                较早记录
              </button>
            </div>
          </section>
        </template>
        <template v-else>
          <h2>查看学习计划</h2>
          <p class="muted">从列表中选择已有计划，或从一次技能评估开始制定新计划。</p>
          <RouterLink class="planning-link" to="/assessments">查看评估</RouterLink>
        </template>
      </section>
    </div>
  </section>

  <dialog
    v-if="revisionDialogOpen"
    ref="revisionDialog"
    class="panel revision-dialog"
    aria-labelledby="revision-heading"
    :aria-busy="revising"
    @cancel.prevent="closeRevision"
  >
    <h2 id="revision-heading">用 DeepSeek 修订计划</h2>
    <p class="muted">修订时会发送原始评估、最新档案、当前计划和最近八次成功修订记录，并优先考虑本次意见。</p>
    <p v-if="selectedText" class="revision-selection"><strong>选中文字</strong><br />{{ selectedText }}</p>
    <fieldset class="revision-options">
      <legend>修订范围</legend>
      <label
        ><input v-model="revisionMode" type="radio" value="SELECTION" :disabled="!selectedText || revising" />
        只改写选中文字</label
      >
      <label
        ><input v-model="revisionMode" type="radio" value="FULL" :disabled="revising" /> 重新生成整份计划</label
      >
    </fieldset>
    <label class="revision-feedback">
      <span>修改意见</span>
      <textarea
        v-model="revisionFeedback"
        maxlength="2000"
        rows="5"
        required
        autofocus
        :disabled="revising"
        placeholder="例如，请增加一个能用测试验证的实操任务。"
      />
    </label>
    <p v-if="revisionMode === 'FULL'" class="muted">整体重生成会重置所有任务进度。若生成失败，原计划保持不变。</p>
    <p v-if="revisionError" class="planning-error" role="alert">{{ revisionError }}</p>
    <p v-if="revisionResult" role="status">{{ revisionResult }}</p>
    <div class="planning-actions">
      <button
        class="planning-button filled"
        type="button"
        :disabled="revising || !revisionFeedback.trim()"
        @click="submitRevision"
      >
        {{ revising ? '修订中…' : '提交修改' }}
      </button>
      <button class="planning-button" type="button" :disabled="revising" @click="closeRevision">关闭</button>
    </div>
  </dialog>
</template>

<style scoped>
.weekly {
  font-size: 13px;
  display: flex;
  align-items: center;
  gap: 7px;
  color: var(--muted);
}
.weekly select {
  background: white;
  padding: 8px;
  border: 1px solid var(--line);
  border-radius: 8px;
  color: var(--ink);
}
.priority-line {
  display: block;
  margin-top: 7px;
  color: var(--teal);
  font-weight: 600;
  overflow-wrap: anywhere;
}
.assessment-entry .planning-actions {
  flex-shrink: 0;
  max-width: 310px;
}

.planning-layout {
  display: grid;
  grid-template-columns: minmax(210px, 1fr) minmax(0, 2.4fr);
  align-items: start;
  gap: 20px;
}
.planning-panel {
  padding: clamp(18px, 3vw, 30px);
  overflow-wrap: anywhere;
}
.planning-panel h2 {
  margin: 0 0 10px;
}
.api-key-panel {
  margin-bottom: 20px;
}
.api-key-panel .planning-actions {
  margin-top: 12px;
}
.api-key-field {
  display: grid;
  gap: 6px;
  max-width: 460px;
  margin-top: 16px;
  font-weight: 600;
}
.api-key-field input {
  width: 100%;
  border: 1px solid #aab8c8;
  border-radius: 8px;
  padding: 10px 12px;
}
.key-privacy-note {
  max-width: 460px;
  margin-top: 6px;
  font-size: 0.9rem;
}
.planning-panel .plan-title {
  margin-top: 8px;
}
.assessment-entry {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 20px;
}
.assessment-entry p {
  margin: 6px 0 0;
}
.saved-plans {
  list-style: none;
  margin: 0 0 12px;
  padding: 0;
}
.saved-plans a {
  display: grid;
  gap: 5px;
  padding: 12px 10px;
  border-bottom: 1px solid var(--line);
}
.saved-plans a.selected {
  background: #eaf1f9;
  border-radius: 7px;
}
.saved-plans span,
.muted,
.plan-source {
  color: var(--muted);
  font-size: 0.9rem;
}
.plan-source,
.task-heading {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px;
}
.plan-title {
  font-size: clamp(1.5rem, 3vw, 2.1rem);
}
.plan-summary {
  line-height: 1.65;
  white-space: pre-line;
}
.recommendation-basis {
  margin: 12px 0;
  color: var(--muted);
}
.recommendation-basis summary {
  cursor: pointer;
  color: #315c87;
}
.plan-progress {
  display: grid;
  gap: 8px;
  padding: 16px;
  margin: 20px 0;
  border-radius: 10px;
  background: #eaf1f9;
}
.plan-progress progress {
  width: 100%;
  accent-color: #315c87;
}
.plan-phase {
  border-top: 1px solid var(--line);
}
.plan-phase ol {
  padding-left: 24px;
}
.plan-phase li {
  padding: 12px 0;
}
.plan-phase li + li {
  border-top: 1px solid var(--line);
}
.task-heading h4 {
  margin: 0;
  font-size: 1rem;
}
.task-status {
  border-radius: 8px;
  background: #eceff2;
  padding: 4px 8px;
  font-size: 0.8rem;
}
.task-status.done {
  background: #e5f0e6;
  color: #31553a;
}
.plan-phase dl {
  display: grid;
  gap: 6px;
}
.plan-phase dt {
  font-weight: 700;
  font-size: 0.85rem;
}
.plan-phase dd {
  margin: 0 0 4px;
  white-space: pre-line;
}
.planning-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}
.planning-button {
  border: 1px solid #aab8c8;
  border-radius: 8px;
  background: white;
  color: var(--ink);
  padding: 8px 13px;
}
.planning-button.filled {
  background: var(--ink);
  color: white;
  padding: 11px 17px;
  flex-shrink: 0;
}
.planning-link {
  color: #315c87;
  text-decoration: underline;
}
.planning-error {
  color: #993b2f;
}
.revision-actions {
  margin: 12px 0 18px;
}
.revision-history {
  border-top: 1px solid var(--line);
  margin-top: 24px;
}
.revision-history-list {
  list-style: none;
  padding: 0;
}
.revision-history-list li {
  padding: 12px 0;
  border-bottom: 1px solid var(--line);
  white-space: pre-line;
}
.revision-history-list blockquote {
  margin: 8px 0;
  padding: 8px 12px;
  background: #f0f3f6;
  border-left: 3px solid #aab8c8;
}
.revision-dialog {
  width: min(calc(100% - 36px), 600px);
  max-height: 90vh;
  margin: auto;
  overflow-y: auto;
  border: 1px solid var(--line);
  color: var(--ink);
  padding: clamp(20px, 4vw, 32px);
}
.revision-dialog::backdrop {
  background: rgb(16 26 38 / 55%);
}
.revision-dialog h2 {
  margin-top: 0;
}
.revision-selection {
  max-height: 120px;
  overflow: auto;
  padding: 12px;
  border-radius: 8px;
  background: #f0f3f6;
  white-space: pre-wrap;
}
.revision-options {
  display: grid;
  gap: 10px;
  margin: 18px 0;
  padding: 12px;
  border: 1px solid var(--line);
  border-radius: 8px;
}
.revision-options label {
  display: flex;
  align-items: center;
  gap: 8px;
}
.revision-feedback {
  display: grid;
  gap: 8px;
  font-weight: 600;
}
.revision-feedback textarea {
  width: 100%;
  resize: vertical;
  border: 1px solid #aab8c8;
  border-radius: 8px;
  padding: 10px 12px;
  font: inherit;
}
@media (max-width: 720px) {
  .planning-layout {
    grid-template-columns: 1fr;
  }
  .assessment-entry {
    display: block;
  }
  .assessment-entry button {
    margin-top: 12px;
  }
}
</style>
