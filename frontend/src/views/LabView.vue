<script setup lang="ts">
import { browserMode } from '../browserApi'
import { computed, reactive, ref } from 'vue'
import { apiError } from '../api'
import { research, type Replay, type Options, type Strategy, type Stage, type Scenario } from '../research'
import Glyph from '../components/Glyph.vue'

import CollectionAgent from '../components/CollectionAgent.vue'
import { useRoute } from 'vue-router'
const route = useRoute()
const agentMode = computed(() => route.query.mode === 'agent')
const options = reactive<Options>({ budget: 16, strategy: 'adaptive', scenario: 'normal', compare: true })
const current = ref<Replay>()
const busy = ref(false)
const error = ref('')
const tab = ref('coverage')
const issuesOnly = ref(false)
const names: Record<Strategy, string> = { adaptive: '按覆盖率调度', sequential: '按列表顺序' }
const stops: Record<Stage, string> = {
  complete: '可用详情已读完',
  budget: '详情预算已用完',
  restricted: '收到限流，已停止',
}
const scenes: Record<Scenario, string> = {
  normal: '正常响应',
  retry: '首次请求返回 503',
  limited: '第 4 次请求返回 429',
}
const flags: Record<string, string> = {
  direct_contact_redacted: '联系方式脱敏',
  html_removed: '移除 HTML',
  script_or_style_block_removed: '去掉脚本与样式',
  unicode_nfkc_normalized: '字符规范化',
}
const tabs = { coverage: '采集覆盖', pipeline: '清洗与融合', log: '请求日志' }
const counts = computed(() => {
  const r = current.value
  return r
    ? [
        ['分页读取', r.listings, r.pages + ' 页列表'],
        ['去重入库', r.inserted, '合并 ' + r.duplicates + ' 条重复'],
        ['有效详情', r.clean, '获取 ' + r.details + ' 份正文'],
        ['技能通过', r.skills.accepted ?? 0, (r.skills.needs_review ?? 0) + ' 项待复核'],
      ]
    : []
})
const bars = computed(() => {
  const r = current.value
  if (!r) return []
  return r.coverage.map((c) => ({
    ...c,
    other: r.comparison?.coverage.find((x) => x.label === c.label)?.count ?? 0,
  }))
})
const history = computed(
  () =>
    current.value?.log
      .map((item, index) => ({ ...item, index: index + 1 }))
      .filter((row) => !issuesOnly.value || row.status !== 200 || row.action === '重试') ?? [],
)
async function run() {
  busy.value = true
  error.value = ''
  try {
    current.value = await research.run({ ...options })
    issuesOnly.value = false
    tab.value = current.value.stop === 'restricted' ? 'log' : 'coverage'
  } catch (e) {
    error.value = apiError(e)
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <section class="page ji-page">
    <header class="ji-heading">
      <div>
        <h1>采集实验室</h1>
        <p v-if="browserMode">对比规则策略，或让 DeepSeek 在限定预算内调度岗位采集。</p>
        <p v-else>比较采集策略，或观察大模型如何根据每轮结果选择下一批任务。</p>
      </div>
      <RouterLink class="ji-btn" to="/quality">查看主库质量 <Glyph name="arrow" :size="15" /></RouterLink>
    </header>
    <div class="ji-tabs lab-tabs" style="margin-bottom: 20px">
      <button :class="{ active: !agentMode }" @click="$router.replace('/lab')">规则策略对比</button>
      <button :class="{ active: agentMode }" @click="$router.replace('/lab?mode=agent')">
        LLM 采集 Agent
      </button>
    </div>
    <CollectionAgent v-if="agentMode" />
    <div v-else class="lab-grid">
      <aside class="ji-card">
        <div class="ji-row">
          <h2>实验设置</h2>
          <span class="ji-pill warm">合成数据</span>
        </div>
        <label class="control"
          ><span
            >详情请求预算 <b>{{ options.budget }} 次</b></span
          >
          <input
            type="range"
            min="1"
            max="64"
            v-model.number="options.budget"
            :disabled="busy"
            aria-label="详情请求预算"
          />
        </label>
        <div class="ji-chips">
          <button
            v-for="n in [4, 8, 16, 32, 56]"
            :disabled="busy"
            :key="n"
            class="budget"
            :class="{ active: options.budget === n }"
            @click="options.budget = n"
          >
            {{ n }}
          </button>
        </div>
        <p>只计算详情请求，失败重试也占用预算。</p>
        <label class="control"
          >调度策略<select class="ji-field" v-model="options.strategy" :disabled="busy">
            <option v-for="(label, name) in names" :key="name" :value="name">{{ label }}</option>
          </select></label
        >
        <p>
          {{
            options.strategy === 'adaptive'
              ? '每次优先采集合格详情最少的方向，根据清洗结果选择下一条。'
              : '从第一页开始，依次处理有详情的岗位。'
          }}
        </p>
        <label class="control"
          >服务响应<select class="ji-field" v-model="options.scenario" :disabled="busy">
            <option v-for="(label, name) in scenes" :key="name" :value="name">{{ label }}</option>
          </select></label
        >
        <label class="lab-check"
          ><input type="checkbox" :disabled="busy" v-model="options.compare" />同时运行另一策略作对照</label
        >
        <button class="ji-btn primary wide" @click="run" :disabled="busy">
          <Glyph v-if="!busy" name="play" :size="16" /><i v-else class="ji-spinner" />{{
            busy ? '采集与清洗中…' : '运行实验'
          }}
        </button>
        <p class="ji-error" v-if="error" role="alert">{{ error }}</p>
        <p class="lab-scope">
          仅访问本机临时 HTTP 服务和示例 CSV，结果写入独立临时库。不会访问外部招聘网站或修改主库。
        </p>
      </aside>
      <div v-if="current" class="ji-stack" :aria-busy="busy">
        <div class="ji-card lab-result">
          <div class="ji-row">
            <h2>本次结果</h2>
            <span class="ji-pill" :class="{ warm: current.stop === 'restricted' }">{{
              stops[current.stop]
            }}</span>
          </div>
          <p>
            {{ names[current.strategy] }} · {{ scenes[current.scenario] }} · 详情请求 {{ current.requests }} /
            {{ current.budget }} · 主实验 {{ current.elapsed }} ms
          </p>
          <div class="run-counts">
            <div v-for="[name, value, description] in counts" :key="name">
              <span>{{ name }}</span
              ><b>{{ value }}</b
              ><small>{{ description }}</small>
            </div>
          </div>
        </div>
        <article class="ji-card">
          <div class="ji-tabs lab-tabs">
            <button v-for="(label, t) in tabs" :key="t" @click="tab = t" :class="{ active: tab === t }">
              {{ label }}
            </button>
          </div>
          <template v-if="tab === 'coverage'">
            <h3>各方向合格岗位详情数</h3>
            <div class="lab-legend">
              <span><i></i>{{ names[current.strategy] }} · 覆盖 {{ current.covered }} / 8</span>
              <span v-if="current.comparison"
                ><i></i>{{ names[current.comparison.strategy] }} · 覆盖 {{ current.comparison.covered }} /
                8</span
              >
            </div>
            <div v-for="row in bars" :key="row.label" class="lab-bar">
              <span>{{ row.label }}</span>
              <div>
                <div><i :style="{ width: (row.count / 7) * 100 + '%' }"></i></div>
                <div v-if="current.comparison"><i :style="{ width: (row.other / 7) * 100 + '%' }"></i></div>
              </div>
              <b
                >{{ row.count }}<span v-if="current.comparison"> / {{ row.other }}</span></b
              >
            </div>
            <p class="ji-hint" v-if="current.comparison">
              同样预算下，主策略获得 {{ current.clean }} 份合格详情，对照策略获得
              {{ current.comparison.clean }} 份。两者覆盖方向数相差
              {{ Math.abs(current.covered - current.comparison.covered) }} 个。
            </p>
            <p>
              每个方向最多有 7 份可获取的详情。用小预算比较早期覆盖，用 56 次预算观察全文过短时的隔离效果。
            </p>
          </template>
          <template v-else-if="tab === 'pipeline'">
            <h3>跨源合并</h3>
            <p>
              根据编号和岗位名称关联 CSV，成功补充 {{ current.joined }} 条记录。另有
              {{ current.issues.length }} 条保留在异常队列。
            </p>
            <p v-for="row in current.issues" :key="row.id" class="ji-note">{{ row.id }} · {{ row.reason }}</p>
            <template v-if="current.example">
              <h3>{{ current.example.id }} · {{ current.example.title }}</h3>
              <div class="ji-chips" v-if="current.example.supplement">
                <span class="ji-pill neutral" v-for="(value, name) in current.example.supplement" :key="name"
                  >{{ name }} · {{ value }}</span
                >
              </div>
              <div class="before-after">
                <div>
                  <h3>原始 HTML</h3>
                  <pre>{{ current.example.before }}</pre>
                </div>
                <div>
                  <h3>清洗后文本</h3>
                  <pre>{{ current.example.after }}</pre>
                </div>
              </div>
              <div class="ji-chips">
                <span class="ji-pill" v-for="flag in current.example.flags" :key="flag">{{
                  flags[flag] ?? flag
                }}</span>
              </div>
              <h3>规则提取结果</h3>
              <p>
                {{ current.example.extracted.education }} · 最低经验
                {{ current.example.extracted.years ?? '未标注' }} 年
              </p>
              <div class="ji-chips">
                <span
                  class="ji-pill neutral"
                  v-for="skill in [
                    ...current.example.extracted.professional,
                    ...current.example.extracted.soft,
                  ]"
                  :key="skill"
                  >{{ skill }}</span
                >
              </div>
              <p>
                提取后还要规范化分类。整批隔离了 {{ current.skills.quarantined || 0 }} 条不合格描述，{{
                  current.skills.needs_review || 0
                }}
                项技能需人工复核。
              </p>
            </template>
            <p v-else class="ji-note">没有成功获取详情，无法对照清洗前后的文本。</p>
          </template>
          <template v-else>
            <div class="ji-row">
              <h3>请求与决策 · {{ history.length }} 条</h3>
              <label class="lab-check"><input type="checkbox" v-model="issuesOnly" />仅异常和重试</label>
            </div>
            <p>503 最多重试一次。收到 401、403 或 429 立即停止后续请求。</p>
            <div class="run-trace" v-if="history.length">
              <div v-for="r in history" :key="r.index">
                <small>{{ r.index }}</small
                ><b>{{ r.action }} {{ r.target }}</b>
                <span :class="['ji-pill', { warm: r.status !== 200 }]">{{ r.status }}</span
                ><span>{{ r.reason }}</span>
              </div>
            </div>
            <p v-else>本次没有异常请求。</p>
          </template>
        </article>
      </div>
      <article class="ji-card lab-intro" v-else>
        <div class="ji-row"><span class="ji-pill">本机实验 · HTTP + CSV + SQLite</span></div>
        <h2>用 16 次详情请求，尽可能覆盖 8 个方向</h2>
        <p>
          实验使用同一组合成岗位，按照职业方向排列。试着先按列表顺序采集，再让调度器根据实际清洗结果分配剩余请求。
        </p>
        <div class="pipeline-steps">
          <div
            v-for="(step, i) in [
              ['读取列表', '请求本机分页接口，识别跨页重复记录。'],
              ['合并来源', '用岗位编号关联 CSV，核对名称并保留冲突。'],
              ['调度详情', '按预算选择下一条请求，观察失败重试和限流停止。'],
              ['清洗与核验', '去除 HTML 和联系信息，提取技能并检查 SQLite 完整性。'],
            ]"
            :key="step[0]"
          >
            <span>{{ i + 1 }}</span>
            <div>
              <strong>{{ step[0] }}</strong>
              <p>{{ step[1] }}</p>
            </div>
          </div>
        </div>
      </article>
    </div>
  </section>
</template>
<style scoped>
.lab-grid {
  display: grid;
  grid-template-columns: minmax(270px, 0.88fr) minmax(0, 2.1fr);
  gap: 20px;
  align-items: start;
}
.control {
  display: grid;
  gap: 9px;
  font-weight: 600;
  font-size: 13px;
  margin-top: 20px;
}
.control span {
  display: flex;
  justify-content: space-between;
}
.control span b {
  color: var(--teal);
}
.control input,
.lab-check input {
  accent-color: var(--teal);
}
.control select {
  font-weight: 400;
}
.control input {
  margin: 5px 0 13px;
  width: 100%;
}
.budget {
  background: #f6f8fb;
  border: 1px solid var(--line);
  border-radius: 7px;
  font-size: 12px;
  padding: 4px 9px;
}
.budget.active {
  background: var(--mint);
  color: var(--teal);
  border-color: #76bfb2;
}
.lab-check {
  display: flex;
  align-items: center;
  gap: 7px;
  margin: 17px 0;
  font-size: 13px;
}
.lab-scope {
  font-size: 12px;
  border-top: 1px solid var(--line);
  padding-top: 16px;
  margin: 19px 0 0;
}
.lab-intro {
  padding: 30px;
}
.lab-intro h2 {
  font-size: 23px;
  margin-top: 20px;
}
.pipeline-steps {
  display: grid;
  margin-top: 28px;
}
.pipeline-steps > div {
  display: flex;
  align-items: flex-start;
  gap: 18px;
  position: relative;
  padding-bottom: 21px;
}
.pipeline-steps > div:not(:last-child)::after {
  content: '';
  position: absolute;
  width: 1px;
  background: #bddfd9;
  top: 36px;
  bottom: 0;
  left: 17px;
}
.pipeline-steps > div > span {
  width: 35px;
  height: 35px;
  display: grid;
  place-items: center;
  flex: none;
  color: var(--teal);
  background: var(--mint);
  border-radius: 12px;
  font-weight: 650;
}
.pipeline-steps p {
  margin: 6px 0 0;
}
.run-counts {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 10px;
  margin-top: 20px;
}
.run-counts div {
  display: grid;
  background: #f3f7fa;
  padding: 14px;
  border-radius: 11px;
  font-size: 13px;
}
.run-counts b {
  font-size: 27px;
  color: var(--ink);
}
.run-counts div:nth-child(3) {
  background: #e9f7f3;
}
.run-counts div:nth-child(3) b {
  color: var(--teal);
}
.lab-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 14px;
  margin: 14px 0 24px;
  font-size: 12px;
  color: var(--muted);
}
.lab-legend i {
  display: inline-block;
  width: 11px;
  height: 10px;
  border-radius: 3px;
  margin-right: 7px;
  background: #1d9485;
}
.lab-legend > span + span i,
.lab-bar > div > div + div i {
  background: #85a5d7;
}
.lab-bar {
  display: grid;
  grid-template-columns: 85px 1fr 50px;
  font-size: 13px;
  align-items: center;
  gap: 12px;
  margin-bottom: 17px;
}
.lab-bar b {
  text-align: right;
}
.lab-bar b span {
  color: #607ba3;
}
.lab-bar > div > div {
  background: #f0f4f7;
  border-radius: 6px;
}
.lab-bar > div > div + div {
  margin-top: 4px;
}
.lab-bar i {
  display: block;
  height: 8px;
  border-radius: 6px;
  background: #1d9485;
}
.before-after {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}
.before-after pre {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  color: #455668;
  background: #f4f7fa;
  padding: 14px;
  font-family: inherit;
  line-height: 1.85;
  border-radius: 9px;
  font-size: 13px;
}
.run-trace {
  max-height: 530px;
  overflow: auto;
}
.run-trace > div {
  display: grid;
  grid-template-columns: 24px 110px 48px 1fr;
  gap: 10px;
  align-items: center;
  padding: 12px 0;
  border-top: 1px solid var(--line);
  font-size: 12px;
}
@media (max-width: 1130px) {
  .run-counts {
    grid-template-columns: repeat(2, 1fr);
  }
  .before-after {
    grid-template-columns: 1fr;
  }
}
@media (max-width: 1030px) {
  .lab-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .lab-intro {
    padding: 22px;
  }
  .lab-intro h2 {
    font-size: 18px;
  }
}
@media (max-width: 560px) {
  .run-trace > div {
    grid-template-columns: 24px 1fr 52px;
  }
  .run-trace > div > span:last-child {
    grid-column: 2/4;
  }
  .lab-tabs button {
    padding: 7px 6px;
  }
  .lab-bar {
    grid-template-columns: 75px 1fr 40px;
  }
}
</style>
