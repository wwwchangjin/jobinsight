<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { authState } from '../auth'
import { apiError } from '../api'
import {
  fmt,
  pct,
  labels,
  states,
  methodNames,
  research,
  type Method,
  type Quality,
  type Kind,
  type Review,
  type ReviewPage,
  type State,
  type ScoreGroup,
} from '../research'
import { jobLink } from '../insight'
import Glyph from '../components/Glyph.vue'

const route = useRoute()
const router = useRouter()
const data = ref<Quality>()
const loading = ref(false)
const error = ref('')
const tab = computed(() => String(route.query.tab || 'pipeline'))
const tabs = computed(() => [
  { key: 'pipeline', name: '处理流程' },
  { key: 'review', name: '人工复核' },
  ...(data.value?.retrieval || data.value?.benchmark ? [{ key: 'eval', name: '效果评测' }] : []),
  ...(data.value?.publicData ? [{ key: 'public', name: '公开数据' }] : []),
])
const selectedKind = ref<Kind | ''>('')
const selectedState = ref<State | ''>('pending')
const review = ref<ReviewPage>()
const busy = ref(false)
const saving = ref(false)
const group = ref<ScoreGroup>('combined')
const sourceGroup = ref('')
const methods: Method[] = ['traditional', 'deepseek', 'union']
const benchmark = computed(() => data.value?.benchmark)
const scores = computed(
  () =>
    benchmark.value?.categories.find((c) => c.label === sourceGroup.value)?.metrics ?? benchmark.value?.metrics,
)
const publicData = computed(() => data.value?.publicData)
const retrieval = computed(() => data.value?.retrieval)
const stepCount = computed(() => {
  const stats = data.value?.summary
  return stats
    ? [
        { name: '岗位入库', value: stats.total, hint: '按来源与岗位编号去重' },
        { name: '完整详情', value: stats.full, hint: '有完整的岗位描述' },
        { name: '清洗通过', value: stats.clean, hint: '移除标签与敏感联系方式' },
        { name: '结构化抽取', value: stats.extracted, hint: '采用当前版本的成功结果' },
        { name: '可用于评估', value: stats.assessable, hint: '至少有一项合格技能' },
      ]
    : []
})
const conflicts = computed(() => Object.values(data.value?.conflicts ?? {}).reduce((a, b) => a + b, 0))
async function load() {
  loading.value = true
  error.value = ''
  try {
    data.value = await research.quality()
  } catch (e) {
    error.value = apiError(e)
  } finally {
    loading.value = false
  }
}
function showKind(kind: Kind) {
  selectedKind.value = kind
  selectedState.value = ''
  void router.push({ name: 'quality', query: { tab: 'review' } })
}
let tick = 0
async function loadReview(offset = 0) {
  const id = ++tick
  busy.value = true
  error.value = ''
  try {
    const response = await research.reviews({
      kind: selectedKind.value || undefined,
      state: selectedState.value || undefined,
      offset,
      limit: 8,
    })
    if (id !== tick) return
    if (offset > 0 && !response.items.length) return await loadReview(Math.max(0, offset - 8))
    review.value = response
  } catch (e) {
    if (id === tick) error.value = apiError(e)
  } finally {
    if (id === tick) busy.value = false
  }
}
async function decide(row: Review, state: State) {
  if (saving.value) return
  saving.value = true
  error.value = ''
  try {
    await research.save(row, state)
    await loadReview(review.value?.offset)
  } catch (e) {
    await loadReview(review.value?.offset)
    error.value = apiError(e)
  } finally {
    saving.value = false
  }
}
watch(
  [tab, selectedKind, selectedState],
  () => {
    if (tab.value === 'review') void loadReview()
  },
  { immediate: true },
)
onMounted(load)
</script>
<template>
  <section class="page ji-page">
    <header class="ji-heading">
      <div>
        <h1>数据质量</h1>
        <p>追踪岗位从入库到技能评估的保留情况，核对来源、冲突和抽取质量。</p>
      </div>
      <RouterLink to="/lab" class="ji-btn"><Glyph name="flask" :size="16" />运行采集实验</RouterLink>
    </header>
    <div class="ji-error" v-if="error" role="alert">
      {{ error }} <button class="ji-link" @click="load">重新读取</button>
    </div>
    <div v-if="loading" class="ji-card ji-empty"><i class="ji-spinner" />正在汇总…</div>
    <template v-else-if="data">
      <div class="tab-links">
        <RouterLink
          v-for="item in tabs"
          :key="item.key"
          :class="{ chosen: tab === item.key }"
          :to="{ name: 'quality', query: { tab: item.key } }"
          >{{ item.name }}</RouterLink
        >
      </div>
      <div v-if="tab === 'pipeline'" class="ji-stack">
        <div class="quality-grid">
          <article class="ji-card">
            <div class="ji-row">
              <h2>数据保留率</h2>
              <span class="ji-pill">可评估 {{ pct(data.summary.assessable, data.summary.total) }}%</span>
            </div>
            <p>分母是当前可展示岗位总数，按岗位去重。</p>
            <div class="funnel" v-for="s in stepCount" :key="s.name">
              <div>
                <b>{{ s.name }}</b
                ><small>{{ s.hint }}</small>
              </div>
              <div class="track"><i :style="{ width: pct(s.value, data.summary.total) + '%' }"></i></div>
              <div>
                <b>{{ fmt(s.value) }}</b
                ><small>{{ pct(s.value, data.summary.total) }}%</small>
              </div>
            </div>
          </article>
          <article class="ji-card">
            <div class="ji-row">
              <h2>复核队列</h2>
              <span class="ji-pill warm">{{ conflicts }} 条线索</span>
            </div>
            <p>点击类别查看证据，复核记录按账号保存。</p>
            <button v-for="(label, k) in labels" :key="k" class="kind-row" @click="showKind(k)">
              <span>{{ label }}</span
              ><b>{{ data.conflicts[k] }}</b
              ><Glyph name="right" :size="16" />
            </button>
          </article>
        </div>
        <div class="quality-grid">
          <article class="ji-card">
            <h2>来源与权限</h2>
            <div class="source-row" v-for="s in data.sources" :key="s.name">
              <h3>
                {{ s.name }} <small>· {{ s.jobs }} 岗</small>
              </h3>
              <div class="ji-chips">
                <span class="ji-pill neutral">{{
                  s.dataset === 'synthetic_demo' ? '合成演示' : '已收录样本'
                }}</span>
                <span class="ji-pill" :class="{ warm: !s.collect }">{{
                  s.collect ? '允许采集' : '未开放新增采集'
                }}</span>
                <span class="ji-pill" :class="{ warm: !s.llm }">{{
                  s.llm ? '可用于模型处理' : '禁用模型处理'
                }}</span>
              </div>
              <p v-if="s.license === 'pending'" class="ji-note">
                来源许可待确认，仅在本机查看现有样本。请勿重新分发岗位原文。
              </p>
            </div>
            <details class="ji-details">
              <summary>{{ data.history.total }} 次运行 · {{ data.history.successful }} 次成功</summary>
              <p>
                累计获取 {{ data.history.incoming }} 条，去重 {{ data.history.duplicates }} 条，新增
                {{ data.history.inserted }} 个岗位。下表最多显示最近 30 次。
              </p>
              <div class="ji-table-wrap">
                <table class="ji-table">
                  <thead>
                    <tr>
                      <th>日期</th>
                      <th>抓取</th>
                      <th>重复</th>
                      <th>入库</th>
                      <th>状态</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr v-for="(run, i) in data.history.recent" :key="i">
                      <td>{{ run.started.slice(0, 10) }}</td>
                      <td>{{ run.incoming }}</td>
                      <td>{{ run.duplicates }}</td>
                      <td>{{ run.inserted }}</td>
                      <td>
                        {{ run.status === 'success' ? '成功' : run.status === 'running' ? '运行中' : '失败' }}
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </details>
          </article>
          <article class="ji-card">
            <h2>抽取与规范化</h2>
            <p v-for="m in data.models" :key="m.prompt">{{ m.model }} · {{ m.prompt }} · {{ m.count }} 岗</p>
            <p v-if="data.tokens">当前成功版本记录的模型用量为 {{ fmt(data.tokens) }} tokens。</p>
            <div class="mini-metrics">
              <div>
                <b>{{ data.normalized.accepted }}</b
                ><span>通过</span>
              </div>
              <div>
                <b>{{ data.normalized.needs_review }}</b
                ><span>待确认</span>
              </div>
              <div>
                <b>{{ data.normalized.filtered }}</b
                ><span>已过滤</span>
              </div>
            </div>
            <p>
              通过的技能记录再次核对原文并按岗位去重，得到 {{ data.summary.pairs }} 对岗位与技能，覆盖
              {{ data.summary.skills }} 个不同技能。
            </p>
            <RouterLink class="ji-link" to="/skills">查看技能关联 <Glyph name="arrow" :size="15" /></RouterLink>
          </article>
        </div>
      </div>
      <div class="ji-stack" v-else-if="tab === 'review'">
        <article class="ji-card">
          <div class="ji-row">
            <h2>复核记录</h2>
            <div class="ji-chips">
              <select v-model="selectedKind" class="ji-field" aria-label="复核类别" :disabled="saving">
                <option value="">全部类别</option>
                <option v-for="(label, k) in labels" :value="k" :key="k">{{ label }}</option>
              </select>
              <select v-model="selectedState" class="ji-field" aria-label="复核状态" :disabled="saving">
                <option value="">全部状态</option>
                <option v-for="(label, k) in states" :value="k" :key="k">{{ label }}</option>
              </select>
            </div>
          </div>
          <p>记录你对当前提取结果的判断。公共统计不会因个人复核而改变，原文或提取版本更新后需要重新核对。</p>
          <div class="ji-chips" v-if="review">
            <span class="ji-pill neutral" v-for="(n, k) in review.counts" :key="k"
              >{{ states[k] }} · {{ n }}</span
            >
          </div>
          <p v-if="!authState.user" class="ji-hint">
            <RouterLink class="ji-link" :to="{ name: 'login', query: { redirect: route.fullPath } }"
              >登录</RouterLink
            >
            后可以保存复核记录。
          </p>
        </article>
        <p v-if="busy" role="status">正在读取证据…</p>
        <template v-if="review">
          <div class="ji-card ji-empty" v-if="!review.items.length">这个筛选范围没有待查看的记录。</div>
          <article v-for="r in review.items" :key="r.key" class="ji-card review-item">
            <div class="ji-row">
              <div class="ji-chips">
                <span class="ji-pill warm">{{ labels[r.kind] }}</span
                ><b>{{ r.reason }}</b>
              </div>
              <RouterLink class="ji-link" :to="jobLink(r.job)"
                >{{ r.job.title }} <Glyph name="arrow" :size="15"
              /></RouterLink>
            </div>
            <div class="comparison">
              <span>{{ r.kind === 'skill' ? '原词' : '列表' }} · {{ r.before }}</span
              ><Glyph name="arrow" :size="16" /><strong>处理结果 · {{ r.after }}</strong>
            </div>
            <p class="review-quote">{{ r.quote || '暂无可展示的原文，建议标记为需核实。' }}</p>
            <div class="ji-row">
              <span class="ji-pill">{{ states[r.state] }}</span>
              <div class="ji-chips" v-if="authState.user">
                <button
                  v-for="(label, k) in states"
                  :key="k"
                  class="ji-btn"
                  :disabled="saving || busy || k === r.state"
                  @click="decide(r, k)"
                >
                  {{ k === 'pending' ? '撤销' : label }}
                </button>
              </div>
            </div>
          </article>
          <div class="ji-row" v-if="review.total">
            <span
              >第 {{ review.offset + 1 }}–{{ review.offset + review.items.length }} 条，共
              {{ review.total }} 条</span
            >
            <div class="ji-inline">
              <button
                class="ji-btn"
                :disabled="!review.offset || busy || saving"
                @click="loadReview(review.offset - review.limit)"
              >
                上一页
              </button>
              <button
                class="ji-btn"
                :disabled="review.offset + review.limit >= review.total || busy || saving"
                @click="loadReview(review.offset + review.limit)"
              >
                下一页
              </button>
            </div>
          </div>
        </template>
      </div>
      <div v-else-if="tab === 'eval'" class="ji-stack">
        <article class="ji-card" v-if="benchmark && scores">
          <div class="ji-row">
            <h2>技能抽取对照 · {{ benchmark.count }} 份已有人工标注</h2>
            <select class="ji-field" v-model="sourceGroup" aria-label="评测职业方向">
              <option value="">全部职业</option>
              <option v-for="row in benchmark.categories" :value="row.label" :key="row.label">
                {{ row.label }} · {{ row.count }} 岗
              </option>
            </select>
          </div>
          <p>基于项目已有的规则与 DeepSeek 输出重新计算，不产生新的模型请求。并集保留任一方法发现的技能。</p>
          <div class="ji-tabs">
            <button :class="{ active: group === 'combined' }" @click="group = 'combined'">全部技能</button>
            <button :class="{ active: group === 'professional' }" @click="group = 'professional'">
              专业技能
            </button>
            <button :class="{ active: group === 'soft' }" @click="group = 'soft'">通用能力</button>
          </div>
          <div class="method-bars">
            <div v-for="m in methods" :key="m">
              <span>{{ methodNames[m] }}</span>
              <div class="track"><i :style="{ width: scores[m][group].f1 + '%' }"></i></div>
              <b>{{ scores[m][group].f1 }}%</b>
            </div>
          </div>
          <p>上图为微平均 F1。先合并所有标注的命中、误报和漏报，再以精确率和召回率的调和平均衡量综合表现。</p>
          <div class="ji-table-wrap">
            <table class="ji-table">
              <thead>
                <tr>
                  <th>方法</th>
                  <th>精确率</th>
                  <th>召回率</th>
                  <th>F1</th>
                  <th>命中</th>
                  <th>误报</th>
                  <th>漏报</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="m in methods" :key="m">
                  <td>{{ methodNames[m] }}</td>
                  <td>{{ scores[m][group].precision }}%</td>
                  <td>{{ scores[m][group].recall }}%</td>
                  <td>
                    <b>{{ scores[m][group].f1 }}%</b>
                  </td>
                  <td>{{ scores[m][group].tp }}</td>
                  <td>{{ scores[m][group].fp }}</td>
                  <td>{{ scores[m][group].fn }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <h3>学历和经验准确率</h3>
          <p v-for="m in ['traditional', 'deepseek'] as const" :key="m">
            {{ methodNames[m] }} · 学历 {{ scores[m].education }}% · 经验 {{ scores[m].experience }}%
          </p>
          <p class="ji-note">
            全部 {{ benchmark.count }} 个岗位、全部技能的 DeepSeek 与规则 F1 差值，经
            {{ benchmark.repetitions }} 次配对重采样，95% 区间为 {{ benchmark.deltaInterval[0] }} 至
            {{ benchmark.deltaInterval[1] }} 个百分点。{{
              benchmark.deltaInterval[0] <= 0 && benchmark.deltaInterval[1] >= 0
                ? '区间包含零，尚不能据此断定哪种方法更优。'
                : '结论仅适用于本次标注样本。'
            }}
          </p>
        </article>
        <article class="ji-card" v-if="retrieval">
          <div class="ji-row">
            <h2>检索回归测试</h2>
            <span class="ji-pill warm"
              >{{ retrieval.mode === 'synthetic' ? '合成题集' : '人工标注反查' }} · {{ retrieval.count }} 条</span
            >
          </div>
          <p v-if="retrieval.mode === 'synthetic'">
            使用预先标注的合成问题，每题对应一个目标岗位。检索题集独立保存在本地，不参与索引构建。
          </p>
          <p v-else>
            从每条人工标注中按原有次序取前三项不同的专业技能，少于三项则全部使用。用这些技能检索，观察原岗位能否被找回。查询不含岗位编号，只展示汇总结果。
          </p>
          <p>
            在同一批
            {{
              retrieval.candidates
            }}
            个岗位上比较三种排序。零相似度按未命中计，分数相同时按入库顺序排列。下方概览展示融合排序的命中数。
          </p>
          <div class="mini-metrics">
            <div>
              <b>{{ retrieval.hit1 }} / {{ retrieval.count }}</b
              ><span>首位命中</span>
            </div>
            <div>
              <b>{{ retrieval.hit3 }} / {{ retrieval.count }}</b
              ><span>前三命中</span>
            </div>
            <div>
              <b>{{ retrieval.mrr }}</b
              ><span>平均倒数排名 MRR</span>
            </div>
          </div>
          <div class="ji-table-wrap">
            <table class="ji-table">
              <thead>
                <tr>
                  <th>排序方法</th>
                  <th>首位命中率</th>
                  <th>前三命中率</th>
                  <th>前五命中率</th>
                  <th>MRR</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="method in retrieval.methods" :key="method.label">
                  <td>{{ method.label }}</td>
                  <td>{{ pct(method.hit1, retrieval.count) }}%</td>
                  <td>{{ pct(method.hit3, retrieval.count) }}%</td>
                  <td>{{ pct(method.hit5, retrieval.count) }}%</td>
                  <td>{{ method.mrr }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p class="ji-note">
            每题只标注一个目标，其他相关岗位也可能符合要求。MRR
            是目标排名倒数的均值，未命中计零。这里衡量找回指定岗位的能力，不代表问答正确率。
          </p>
          <div v-if="retrieval.items.length" class="ji-table-wrap">
            <table class="ji-table">
              <thead>
                <tr>
                  <th>检索词</th>
                  <th>目标岗位</th>
                  <th>实际第一名</th>
                  <th>目标排名</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="row in retrieval.items" :key="row.query">
                  <td>{{ row.query }}</td>
                  <td>
                    <RouterLink class="ji-link" :to="jobLink({ source: 'studio_synthetic', id: row.expected })">{{
                      row.expected
                    }}</RouterLink>
                  </td>
                  <td>{{ row.first }}</td>
                  <td>
                    <span class="ji-pill" :class="{ warm: row.rank !== 1 }">{{ row.rank ?? '未命中' }}</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </article>
        <p v-if="!benchmark && !retrieval" class="ji-note">当前库没有关联的标注评测集。</p>
      </div>
      <div v-else-if="tab === 'public' && publicData" class="ji-stack">
        <article class="ji-card">
          <div class="ji-row">
            <h2>{{ publicData.provider }}</h2>
            <span class="ji-pill neutral">文件快照 · {{ publicData.date }}</span>
          </div>
          <p>来自已下载的公开 CSV。仅汇总用工形式、登记日期、招聘人数和文本长度，不展示企业联系人。</p>
          <div class="mini-metrics">
            <div>
              <b>{{ fmt(publicData.records) }}</b
              ><span>登记记录</span>
            </div>
            <div>
              <b>{{ fmt(publicData.openings) }}</b
              ><span>招聘人数合计</span>
            </div>
            <div>
              <b>{{ publicData.medianLength }} 字</b><span>岗位要求长度中位数</span>
            </div>
          </div>
          <p class="ji-note">
            其中 {{ fmt(publicData.short) }} 条要求不超过 20 字，占
            {{ pct(publicData.short, publicData.records) }}%。仅 {{ fmt(publicData.long) }} 条达到 100
            字。这个来源单独分析，未并入主库的技能和薪资口径。
          </p>
          <div class="quality-grid">
            <div>
              <h3>用工形式</h3>
              <div class="method-bars">
                <div v-for="f in publicData.forms" :key="f.label">
                  <span>{{ f.label }}</span>
                  <div class="track"><i :style="{ width: pct(f.count, publicData.records) + '%' }"></i></div>
                  <b>{{ fmt(f.count) }}</b>
                </div>
              </div>
            </div>
            <div>
              <h3>登记月份</h3>
              <div class="method-bars">
                <div v-for="f in publicData.months" :key="f.label">
                  <span>{{ f.label }}</span>
                  <div class="track">
                    <i
                      :style="{ width: pct(f.count, Math.max(...publicData.months.map((k) => k.count))) + '%' }"
                    ></i>
                  </div>
                  <b>{{ fmt(f.count) }}</b>
                </div>
              </div>
            </div>
          </div>
        </article>
      </div>
      <p class="ji-note" v-else>当前数据库没有选定的分析资料。可在处理流程中查看本库统计。</p>
    </template>
  </section>
</template>
<style scoped>
.tab-links {
  display: flex;
  flex-wrap: wrap;
  gap: 25px;
  margin-bottom: 22px;
  border-bottom: 1px solid var(--line);
}
.tab-links a {
  padding: 8px 1px 12px;
  color: var(--muted);
  border-bottom: 2px solid transparent;
  font-weight: 600;
}
.tab-links .chosen {
  color: var(--teal);
  border-bottom-color: var(--teal);
}
.quality-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.45fr) minmax(0, 1fr);
  gap: 18px;
}
.funnel {
  display: grid;
  grid-template-columns: 180px 1fr 54px;
  align-items: center;
  gap: 16px;
  margin-top: 19px;
  font-size: 13px;
}
.funnel > div:last-child {
  text-align: right;
}
.funnel small {
  display: block;
  font-size: 11px;
}
.track {
  background: #eff3f7;
  border-radius: 6px;
}
.track i {
  display: block;
  height: 13px;
  border-radius: 6px;
  background: #2f9a8a;
}
.kind-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 18px 0;
  width: 100%;
  border: 0;
  border-top: 1px solid var(--line);
  background: none;
  font-size: 14px;
}
.kind-row:hover {
  color: var(--teal);
}
.kind-row b {
  margin-left: auto;
}
.source-row {
  margin: 10px 0 18px;
}
.mini-metrics {
  display: grid;
  gap: 10px;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  margin: 18px 0;
}
.mini-metrics div {
  display: grid;
  gap: 2px;
  padding: 16px;
  background: #f2f6f9;
  border-radius: 10px;
}
.mini-metrics b {
  font-size: 23px;
  color: var(--ink);
}
.mini-metrics span {
  font-size: 12px;
  color: var(--muted);
}
.ji-page select.ji-field {
  width: auto;
  max-width: 100%;
  padding-block: 8px;
  font-size: 13px;
}
.comparison {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  margin: 15px 0;
  align-items: center;
  font-size: 13px;
}
.review-quote {
  background: #f7f9fb;
  padding: 10px 14px;
  border-radius: 8px;
}
.review-item .ji-btn {
  font-size: 12px;
  padding: 6px 11px;
  min-height: 34px;
}
.method-bars {
  display: grid;
  gap: 14px;
  margin: 22px 0;
}
.method-bars > div {
  display: grid;
  grid-template-columns: 102px 1fr 66px;
  align-items: center;
  gap: 12px;
  font-size: 13px;
}
.method-bars b {
  text-align: right;
}
.method-bars > div:first-child .track i {
  background: #89a8d4;
}
.method-bars > div:nth-child(3) .track i {
  background: #daa572;
}
@media (max-width: 1120px) {
  .quality-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
@media (max-width: 620px) {
  .funnel {
    grid-template-columns: 92px 1fr 49px;
    gap: 10px;
  }
  .funnel > div:first-child small {
    display: none;
  }
  .mini-metrics {
    gap: 5px;
  }
  .mini-metrics div {
    padding: 9px;
  }
  .mini-metrics b {
    font-size: 17px;
  }
  .method-bars > div {
    gap: 7px;
    grid-template-columns: 90px 1fr 59px;
    font-size: 12px;
  }
  .tab-links {
    gap: 14px;
    font-size: 13px;
  }
}
</style>
