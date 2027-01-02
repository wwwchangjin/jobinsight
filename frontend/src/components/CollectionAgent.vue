<script setup lang="ts">
import { onMounted, ref, reactive, watch } from 'vue'
import { requireAI } from '../aiSession'
import { browserMode } from '../browserApi'
import { apiError, client } from '../api'

type Event = { id: number; group: number; records: number; clean: number; unseen: number; status: number }
type Trace = { reason: string; tool: string; observations: Event[]; tokens: number }
type Report = {
  samples?: {id:string; title:string; agency:string; date:string}[]
  source: string
  snapshot: string | null
  audit?: { present: number; cities: number; categories: number } | null
  goal: string
  budget: number
  rounds: number
  calls: number
  tokens: number
  model: string
  stop: string
  requests: number
  records: number
  unique: number
  clean: number
  covered: number
  unseen: number
  labels: Record<number, string>
  trace: Trace[]
}
const report = ref<Report>()
const info = ref<{ configured: boolean; online: boolean; batches: number; latest?: Report }>()
const form = reactive({ source: browserMode ? 'snapshot' : 'studio', goal: 'coverage', rounds: 4, budget: 10, scenario: 'normal' })
const busy = ref(false)
const consent = ref(false)
const error = ref('')
watch(
  () => form.source,
  (v) => {
    form.budget = v === 'public' || v === 'nyc' ? 4 : 10
    consent.value = false
  },
)
watch(
  () => [form.budget, form.rounds, form.scenario, form.goal],
  () => {
    consent.value = false
  },
)
const sources: Record<string, string> = {
  nyc: '纽约市政府开放招聘',
  snapshot: '课堂岗位库',
  public: 'BOSS 公开首页',
  boss: 'BOSS 本地批次',
  studio: '合成 HTTP 数据',
}
const tools: Record<string, string> = {
  fetch_home: '采集公开首页',
  fetch_public: '读取公开详情',
  read_batch: '读取并核验批次',
  fetch_page: '请求列表页',
  fetch_details: '获取岗位详情',
  stop: '主动停止',
}
const stops: Record<string, string> = {
  budget: '已达到请求预算',
  rounds: '已达到决策上限',
  restricted: '响应不符合要求，已停止',
  model_stop: '模型决定停止',
  complete: '任务已处理完',
  model_error: '模型服务失败，未自动重试',
  invalid: '动作或输入校验失败，已停止',
  source_error: '数据源读取失败',
}
onMounted(async () => {
  try {
    const { data } = await client.get('/studio/agent')
    info.value = data
    report.value = data.latest
    if (data.latest && data.online && data.latest.source === 'public') form.source = 'public'
    else if (data.batches) form.source = 'boss'
  } catch (e) {
    error.value = apiError(e)
  }
})
async function run() {
  if (!consent.value || busy.value) return
  if (browserMode && !requireAI()) return
  busy.value = true
  error.value = ''
  report.value = undefined
  try {
    report.value = (
      await client.post(
        '/studio/agent',
        { ...form, confirm: true, allowPublic: form.source === 'public' },
        {
          headers: { 'X-JobInsight-Run': 'agent', ...(browserMode ? {'X-DeepSeek-API-Key':'browser'} : {}) },
          timeout: 235000,
        },
      )
    ).data
  } catch (e) {
    error.value = apiError(e)
  } finally {
    busy.value = false
    consent.value = false
  }
}
</script>
<template>
  <div class="agent-layout">
    <aside class="ji-card">
      <div class="ji-row">
        <h2>任务设置</h2>
        <span class="ji-pill">DeepSeek</span>
      </div>
      <fieldset :disabled="busy">
        <label
          >采集来源<select class="ji-field" v-model="form.source">
            <option v-if="info?.online" value="public">BOSS 公开首页 · 在线</option>
            <option v-if="browserMode" value="snapshot">课堂岗位库 · 分批核验</option>
            <option v-if="browserMode" value="nyc">纽约市开放招聘 · 在线采集</option>
            <option v-if="!browserMode" value="boss" :disabled="!info?.batches">
              BOSS 本地导出 · {{ info?.batches ?? 0 }} 批
            </option>
            <option value="studio">合成岗位 · 采集回放</option>
          </select></label
        >
        <p v-if="form.source === 'public'">
          先核对 robots，再按预算访问首页和最多 3
          条公开详情。遇到重定向、验证或限流即停。仅在本机保存待审样本。
        </p>
        <p v-else-if="form.source === 'nyc'">读取 <a href="https://data.cityofnewyork.us/d/kpav-sd4t" target="_blank" rel="noopener noreferrer">纽约市政府开放数据 ↗</a> 的机构统计，每个批次读取最多 10 条公开岗位。正文长度达到 100 个字符计为合格，仅本次展示。</p>
        <p v-else-if="form.source === 'snapshot'">按职业方向分批检查已收录的真实岗位，统计去重和完整详情数量。</p>
        <p v-else>
          {{
            form.source === 'boss'
              ? '使用原采集器的本地文件，按岗位编号与主库比对，不联网抓取 BOSS。'
              : '工具可按需翻页、获取详情，并根据返回结果调整计划。'
          }}
        </p>
        <label
          >采集目标<select class="ji-field" v-model="form.goal">
            <option value="coverage">覆盖更多职业方向</option>
            <option value="quality">获取更多合格详情</option>
          </select></label
        >
        <label v-if="form.source === 'studio'"
          >服务响应<select class="ji-field" v-model="form.scenario">
            <option value="normal">正常响应</option>
            <option value="retry">首条详情首次返回 503</option>
            <option value="limited">第 4 次详情请求限流</option>
          </select></label
        >
        <label
          >模型决策上限 · {{ form.rounds }} 轮<input
            type="range"
            min="1"
            max="4"
            v-model.number="form.rounds"
        /></label>
        <label
          >工具预算 · {{ form.budget }} {{ ['boss','snapshot','nyc'].includes(form.source) ? '批' : '次请求'
          }}<input type="range" min="1" :max="form.source === 'public' ? 4 : 16" v-model.number="form.budget"
        /></label>
        <p>每轮最多执行 4 个动作。仅向模型发送任务类型、匿名编号和汇总数字。结果仅本次展示，不修改主库。</p>
        <p v-if="!browserMode && info && !info.configured" class="ji-error">未配置服务端 DeepSeek 密钥。可切换到规则实验。</p>
        <label class="consent"
          ><input type="checkbox" v-model="consent" />同意{{
            form.source === 'public' ? '联网读取公开岗位和' : ''
          }}本次最多 {{ form.rounds }} 次付费模型调用</label
        >
        <button class="ji-btn primary" :disabled="(!browserMode && !info?.configured) || !consent || busy" @click="run">
          {{ busy ? '模型正在调度…' : '启动 Agent' }}
        </button>
      </fieldset>
      <p v-if="error" role="alert" class="ji-error">{{ error }}</p>
    </aside>
    <article class="ji-card" aria-live="polite">
      <template v-if="report">
        <div class="ji-row">
          <h2>最近一次运行</h2>
          <span
            class="ji-pill"
            :class="{ warm: ['invalid', 'restricted', 'model_error', 'source_error'].includes(report.stop) }"
            >{{ stops[report.stop] }}</span
          >
        </div>
        <p>
          {{ sources[report.source] }} · {{ report.goal === 'quality' ? '详情质量' : '职业覆盖' }} ·
          {{ report.model || '未收到模型响应' }} · {{ report.calls }} / {{ report.rounds }} 轮 ·
          {{ report.tokens }} tokens
        </p>
        <div class="metrics">
          <div>
            <b>{{ report.requests }} / {{ report.budget }}</b
            >工具预算
          </div>
          <div>
            <b>{{ report.unique }}</b
            >唯一岗位编号
          </div>
          <div>
            <b>{{ report.clean }}</b
            >合格详情
          </div>
          <div>
            <b>{{ report.covered }}</b
            >{{ report.source === 'public' ? '已获取详情的方向' : '合格详情方向' }}
          </div>
        </div>
        <p>
          读取 {{ report.records }} 条列表，按岗位编号去重后剩 {{ report.unique }} 条。<span
            v-if="['boss','public'].includes(report.source)"
            >采集时有 {{ report.unseen }} 条不在主库。</span
          >
        </p>
        <details v-if="report.samples?.length" class="ji-details">
          <summary>查看本次采集的 {{ report.samples.length }} 条公开岗位</summary>
          <p v-for="(row,i) in report.samples" :key="i"><b>{{ row.title }}</b><br>{{ row.agency }} · {{ row.date }} · #{{row.id}}</p>
        </details>
        <p v-if="report.audit?.present" class="audit">
          当前主库匹配到 <b>{{ report.audit.present }}</b> 个岗位编号，分布在
          {{ report.audit.cities }} 个城市、{{ report.audit.categories }} 个职业分类中。
          <RouterLink to="/jobs">查看岗位库 →</RouterLink>
        </p>
        <p v-if="report.source === 'public' && report.audit?.present">
          入库时还会检查同公司、同城市和相同职位的重复记录。仅有列表信息的岗位不参与技能匹配。
        </p>
        <p v-if="report.trace.some((t) => t.observations.some((e) => e.status === 302))">
          详情页返回 HTTP 302 重定向。Agent 已停止访问，保留此前读取的列表。
        </p>
        <p v-if="report.snapshot">
          本地批次 · <code>{{ report.snapshot }}</code>
        </p>
        <h3>决策与执行记录</h3>
        <div v-for="(step, i) in report.trace" :key="i" class="step">
          <strong>第 {{ i + 1 }} 轮 · {{ tools[step.tool] }}</strong
          ><small>{{ step.tokens }} tokens</small>
          <p>{{ step.reason }}</p>
          <div class="events">
            <span
              v-for="event in step.observations"
              :key="event.id"
              class="ji-pill"
              :class="{ warm: event.status !== 200 }"
            >
              #{{ event.id }} {{ report.labels[event.group] || '列表' }} ·
              {{
                event.status !== 200
                  ? 'HTTP ' + event.status
                  : (event.records ? event.records + ' 条 ' : '') + (event.group ? event.clean + ' 合格' : '')
              }}
            </span>
          </div>
        </div>
        <p v-if="report.trace.length < report.calls">
          最后一轮未完成，已保留前面各轮的结果。检查密钥、服务状态和数据源后可重新运行。
        </p>
      </template>
      <template v-else>
        <span class="ji-pill">{{ busy ? '任务进行中' : '等待任务' }}</span>
        <h2 class="lead">{{ busy ? '正在执行采集任务，请留在本页' : '模型怎样决定下一步？' }}</h2>
        <p>
          从可用工具中选择批次或页面，执行后观察去重数量、合格详情和职业覆盖。下一轮将根据这些结果重新分配预算。
        </p>
        <div
          class="step"
          v-for="(line, i) in [
            '观察 · 检查可选编号、已有详情数和剩余预算',
            '执行 · 校验模型指令，依次读取选中的数据',
            '反馈 · 用实际结果更新任务，遇到访问限制立即停止',
          ]"
          :key="i"
        >
          {{ line }}
        </div>
      </template>
    </article>
  </div>
</template>
<style scoped>
.agent-layout {
  display: grid;
  grid-template-columns: minmax(290px, 0.9fr) minmax(0, 2.1fr);
  gap: 20px;
  align-items: start;
}
fieldset {
  padding: 0;
  margin: 0;
  border: 0;
  min-width: 0;
}
label {
  display: grid;
  gap: 9px;
  margin: 19px 0 10px;
  font-size: 13px;
  font-weight: 600;
}
input {
  accent-color: var(--teal);
}
.consent {
  display: flex;
  align-items: center;
  font-weight: 400;
}
button {
  width: 100%;
}
p {
  line-height: 1.8;
  font-size: 13px;
  color: var(--muted);
  margin: 10px 0;
  overflow-wrap: anywhere;
}
.lead,
h3 {
  margin: 24px 0 12px;
}
.metrics {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 9px;
  margin-top: 20px;
}
.metrics div {
  background: var(--mint);
  padding: 14px;
  border-radius: 12px;
  font-size: 12px;
}
.metrics b {
  display: block;
  color: var(--teal);
  font-size: 22px;
  margin-bottom: 6px;
}
.step {
  border-top: 1px solid var(--line);
  padding: 18px 0;
  font-size: 14px;
}
.audit {
  padding: 12px;
  background: var(--mint);
  border-radius: 10px;
  color: var(--teal);
}
.audit a {
  color: inherit;
  font-weight: 600;
}
code {
  overflow-wrap: anywhere;
}
.events {
  display: flex;
  gap: 7px;
  flex-wrap: wrap;
}
small {
  float: right;
  color: var(--muted);
}
@media (max-width: 960px) {
  .agent-layout {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 620px) {
  .metrics {
    grid-template-columns: repeat(2, 1fr);
  }
  small {
    display: block;
    float: none;
  }
}
</style>
