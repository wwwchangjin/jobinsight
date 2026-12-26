<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { apiError } from '../api'
import {
  insight,
  type BatchImport,
  type BatchScores,
  type BatchRow,
  type Criterion,
  type PersonalTarget,
  type TargetHint,
  type Inputs,
} from '../insight'
import Glyph from './Glyph.vue'
import ResourceLinks from './ResourceLinks.vue'

const props = defineProps<{ profile: Inputs; status: Record<Criterion, string> }>()
const emit = defineEmits<{ review: [job: PersonalTarget, hints: TargetHint[]] }>()
const modal = ref<HTMLDialogElement>()
const file = ref<HTMLInputElement>()
const batch = ref<BatchImport>()
const scores = ref<BatchScores>()
const error = ref('')
const busy = ref(false)
const filter = ref('')
const sufficient = ref(false)
const selectedSkill = ref('')
const position = ref(0)
const pageSize = 8
const reasons: Record<string, string> = {
  fields: '列数不符、字段格式异常或含联系方式',
  missing: '缺少岗位名称或要求',
  long: '岗位要求超过 8,000 字',
  duplicate: '内容重复',
  optional: '只识别到加分项',
  unknown: '未识别到技能',
  too_many_skills: '技能超过 60 项，请精简后重试',
}
const template = [
  '岗位名称,公司,城市,职业方向,岗位要求',
  '数据分析实习生,春谷（合成）,北京,软件开发,"本科，在校生。掌握 SQL、Python 和 Excel。了解 Power BI 者优先。"',
  '接口开发工程师,远帆（合成）,杭州,软件开发,"本科，1–3年开发经验。使用 Python、FastAPI 和 Git，掌握 Docker。"',
  '运维工程师,远帆（合成）,杭州,软件开发,"大专及以上，3年以上工作经验。熟悉 Linux、Docker、Kubernetes 和 Git。"',
  '业务分析师,沧海（合成）,上海,金融财会,"本科，经验不限。熟悉 SQL、Excel 和 Power BI，具备沟通能力。"',
].join('\r\n')
const demo = template + '\r\n' + template.split('\r\n')[2] + '\r\n待补全岗位,星光（合成）,深圳,软件开发,'
const templateLink = 'data:text/csv;charset=utf-8,' + encodeURIComponent('\uFEFF' + template)
const available = computed(() => {
  const q = filter.value.trim().toLowerCase()
  const items = batch.value?.items || []
  return (scores.value?.ranking || [])
    .map((score) => ({ ...score, item: items[score.index] }))
    .filter(
      (row) =>
        row.item &&
        (!sufficient.value || !row.sparse) &&
        [
          row.item.target.title,
          row.item.company,
          row.item.city,
          row.item.target.category,
          ...row.matched,
          ...row.gaps,
        ].some((t) => t?.toLowerCase().includes(q)),
    )
})
const page = computed(() => available.value.slice(position.value, position.value + pageSize))
const related = computed(() => scores.value?.gaps.find((s) => s.name === selectedSkill.value))
watch([sufficient, filter], () => {
  position.value = 0
})
let pending: AbortController | undefined
let signature = ''
function cancel() {
  pending?.abort()
  busy.value = false
}
function reset() {
  cancel()
  error.value = ''
  batch.value = scores.value = undefined
  selectedSkill.value = filter.value = signature = ''
  position.value = 0
  sufficient.value = false
  if (file.value) file.value.value = ''
}
function identity() {
  const { skills, education, years, graduate } = props.profile
  return JSON.stringify([skills, education, years, graduate])
}
function open() {
  modal.value?.showModal()
  modal.value?.scrollTo({ top: 0 })
  if (batch.value?.items.length && (signature !== identity() || !scores.value)) void compare()
}
async function compare(source?: { kind: 'csv' | 'json'; bytes: Blob }) {
  cancel()
  if (source) reset()
  const request = (pending = new AbortController())
  busy.value = true
  error.value = ''
  try {
    if (source) {
      const preview = await insight.postings(source.kind, source.bytes, request.signal)
      if (request.signal.aborted) return
      batch.value = preview
    }
    if (!batch.value?.items.length) return
    scores.value = undefined
    selectedSkill.value = ''
    position.value = 0
    const result = await insight.compareList(
      props.profile,
      batch.value.items.map((row) => row.target),
      request.signal,
    )
    if (request.signal.aborted) return
    scores.value = result
    signature = identity()
  } catch (e) {
    if (!request.signal.aborted) error.value = apiError(e)
  } finally {
    if (request === pending) busy.value = false
  }
}
function showDemo() {
  void compare({ kind: 'csv', bytes: new Blob([demo]) })
}
function pick() {
  const selected = file.value?.files?.item(0)
  if (!selected) return
  if (file.value) file.value.value = ''
  const kind = selected.name.split('.').pop()?.toLowerCase()
  if (kind !== 'csv' && kind !== 'json') {
    error.value = '请选择 CSV 或 JSON 文件。'
    return
  }
  if (!selected.size || selected.size > 512 * 1024) {
    error.value = '请选择非空且不大于 512 KB 的岗位表。'
    return
  }
  void compare({ kind, bytes: selected })
}
function review(row: BatchRow) {
  modal.value?.close()
  emit(
    'review',
    row.target,
    row.hints.map((hint) => ({ ...hint, sourceRow: row.row })),
  )
}
onBeforeUnmount(cancel)
defineExpose({ open, reset })
</script>
<template>
  <dialog class="batch" aria-labelledby="batch-heading" ref="modal" @close="cancel">
    <header class="ji-row">
      <h2 id="batch-heading"><Glyph name="stack" /> 批量对比岗位表</h2>
      <button class="ji-btn" type="button" @click="modal?.close()" aria-label="关闭岗位表">
        <Glyph name="close" />
      </button>
    </header>
    <div class="batch-body">
      <p>
        使用本次核对的
        {{ profile.skills.length }} 项简历技能。请只导入可自行使用的岗位数据，先移除姓名和联系方式。
      </p>
      <div class="inbox">
        <div class="ji-inline">
          <input type="file" ref="file" accept=".csv,.json" hidden @change="pick" />
          <button class="ji-btn primary" type="button" :disabled="busy" @click="file?.click()">
            <Glyph name="upload" :size="16" />{{ batch ? '更换岗位表' : '选择岗位表' }}
          </button>
          <button class="ji-btn" v-if="!batch" type="button" :disabled="busy" @click="showDemo">
            体验示例清单
          </button>
          <button class="ji-link" v-else type="button" :disabled="busy" @click="reset">清空清单</button>
          <a :href="templateLink" class="ji-link" download="岗位模板.csv"
            ><Glyph name="download" :size="15" />下载 CSV 模板</a
          >
        </div>
        <details>
          <summary>CSV 或 JSON · 最多 100 条，512 KB</summary>
          <p>
            必填“岗位名称”和“岗位要求”。可选公司、城市、职业方向、学历和工作经验。不同的职责或要求列会合并，其他列忽略。支持
            UTF-8、GB18030 和带表头的制表符分隔文件。
          </p>
          <p>JSON 可使用对象数组，也可将数组放在 items 字段中。例如</p>
          <code
            >[{"title":"数据分析师","city":"上海","description":"熟悉 SQL、Python、Excel，掌握 Git
            者优先。"}]</code
          >
          <p>
            同名、同公司、同城市，且方向、条件和清洗后的要求相同，才视为重复。批量识别依赖本地词典。每条要求最多
            8,000 字，请对照原文件核实。
          </p>
        </details>
      </div>
      <p v-if="busy" role="status" class="ji-hint"><i class="ji-spinner" />正在清洗、去重和比对技能…</p>
      <p v-if="error" role="alert" class="ji-error">
        {{ error }}
        <button v-if="batch?.items.length && !scores" class="ji-link" @click="compare()">重试比对</button>
      </p>
      <template v-if="batch && !busy">
        <div class="summary">
          <div>
            <span>读取岗位</span><b>{{ batch.total }}</b>
          </div>
          <div>
            <span>可比较</span><b>{{ batch.items.length }}</b>
          </div>
          <div>
            <span>跳过</span><b>{{ batch.skipped.length }}</b>
          </div>
          <div>
            <span>正文已脱敏</span><b>{{ batch.redacted }}</b>
          </div>
        </div>
        <details class="skips" v-if="batch.skipped.length">
          <summary>查看 {{ batch.skipped.length }} 条跳过原因</summary>
          <ul>
            <li v-for="s in batch.skipped" :key="s.row">
              第 {{ s.row }} 条 · {{ reasons[s.reason]
              }}<span v-if="s.duplicate">，与第 {{ s.duplicate }} 条相同</span>
            </li>
          </ul>
        </details>
        <template v-if="scores">
          <div v-if="scores.gaps.length" class="gap-strip">
            <h3>这批岗位中常见的未匹配技能</h3>
            <div class="ji-chips">
              <button
                type="button"
                class="skill"
                v-for="skill in scores.gaps"
                :key="skill.name"
                :aria-pressed="selectedSkill === skill.name"
                @click="selectedSkill = selectedSkill === skill.name ? '' : skill.name"
              >
                {{ skill.name }} · {{ skill.count }} 岗 <Glyph name="book" :size="13" />
              </button>
            </div>
            <ResourceLinks v-if="related" :items="related.resources" />
          </div>
          <div class="ji-row">
            <input
              class="ji-field search"
              v-model="filter"
              type="search"
              aria-label="筛选导入的岗位"
              placeholder="筛选岗位、公司、城市、方向或技能"
            />
            <label class="sufficient"><input type="checkbox" v-model="sufficient" />至少有 3 项要求</label>
          </div>
          <p>按技能覆盖率排序，同分时优先显示匹配分值更高的岗位。加分项暂不计分，核对时可以调整。</p>
          <p v-if="!available.length" class="ji-note">当前条件没有符合的岗位。</p>
          <article v-for="row in page" :key="row.index" class="target-row">
            <div class="ji-row">
              <div>
                <h3>{{ row.item.target.title }}</h3>
                <small>{{
                  ['第 ' + row.item.row + ' 条', row.item.company, row.item.city, row.item.target.category]
                    .filter(Boolean)
                    .join(' · ')
                }}</small>
              </div>
              <strong>{{ row.score }}%</strong>
            </div>
            <div class="conditions">
              <span>学历 · {{ row.item.target.education }}（{{ status[row.checks.education] }}）</span>
              <span>经验 · {{ row.item.target.experience }}（{{ status[row.checks.experience] }}）</span>
            </div>
            <p>已匹配　{{ row.matched.join('、') || '无' }}</p>
            <p v-if="row.gaps.length" class="gap">未体现　{{ row.gaps.join('、') }}</p>
            <div class="ji-row bottom">
              <small
                >{{ row.matched.length }} / {{ row.item.target.skills.length }} 项匹配{{
                  row.sparse ? ' · 证据较少' : ''
                }}</small
              >
              <button type="button" class="ji-link" @click="review(row.item)">
                核对并选用 <Glyph name="arrow" :size="14" />
              </button>
            </div>
          </article>
          <div class="ji-row" v-if="available.length > pageSize">
            <button type="button" class="ji-btn" :disabled="!position" @click="position -= pageSize">
              上一页
            </button>
            <small
              >第 {{ position + 1 }}–{{ Math.min(position + pageSize, available.length) }} 条，共
              {{ available.length }} 条</small
            >
            <button
              type="button"
              class="ji-btn"
              :disabled="position + pageSize >= available.length"
              @click="position += pageSize"
            >
              下一页
            </button>
          </div>
        </template>
      </template>
      <p class="privacy">
        <Glyph name="protect" :size="15" />
        文件只交给本地服务解析，岗位清单留在当前页面，不写入岗位库或发送给模型。选用单个岗位后，可另行保存已核对的评估。
      </p>
    </div>
  </dialog>
</template>

<style scoped>
.batch {
  margin: auto;
  color: var(--ink);
  background: white;
  padding: 0;
  width: min(710px, calc(100% - 28px));
  max-height: 90dvh;
  overflow-y: auto;
  overscroll-behavior: contain;
  border: 1px solid var(--line);
  border-radius: 18px;
  box-shadow: 0 25px 70px #142d3533;
  overflow-wrap: anywhere;
}
.batch::backdrop {
  background: #10232880;
}
.batch header {
  position: sticky;
  top: 0;
  z-index: 3;
  padding: 12px 24px;
  background: white;
  border-bottom: 1px solid var(--line);
}
.batch h2,
.batch h3 {
  margin: 0;
  display: flex;
  align-items: center;
  gap: 8px;
}
.batch h3 {
  font-size: 15px;
}
.batch header .ji-btn {
  min-height: 32px;
  padding: 6px;
}
.batch-body {
  padding: 10px 24px 16px;
}
.inbox {
  padding: 16px;
  background: #f5f9fb;
  border-radius: 12px;
  margin-bottom: 18px;
}
.inbox details,
.skips {
  margin-top: 14px;
  font-size: 13px;
}
.batch summary {
  color: var(--teal);
  cursor: pointer;
  line-height: 1.6;
  font-size: 13px;
}
.batch code {
  line-height: 1.7;
  white-space: pre-wrap;
}
.summary {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 8px;
}
.summary div {
  display: grid;
  gap: 5px;
  color: var(--muted);
  font-size: 12px;
  padding: 10px 13px;
  border: 1px solid var(--line);
  border-radius: 9px;
}
.summary b {
  font-size: 22px;
  font-variant-numeric: tabular-nums;
  color: var(--ink);
}
.skips ul {
  max-height: 160px;
  overflow: auto;
  line-height: 1.8;
  color: var(--muted);
}
.gap-strip {
  margin: 22px 0;
}
.gap-strip h3 {
  margin-bottom: 12px;
}
.skill {
  display: inline-flex;
  max-width: 100%;
  align-items: center;
  gap: 5px;
  border: 1px solid #f6d6ac;
  background: #fff6eb;
  color: #884417;
  border-radius: 8px;
  padding: 7px 9px;
  overflow-wrap: anywhere;
  text-align: left;
  font-size: 12px;
}
.skill[aria-pressed='true'],
.skill:hover {
  border-color: var(--teal);
  background: var(--mint);
  color: var(--teal);
}
.search {
  max-width: 340px;
  font-size: 13px;
}
.sufficient {
  display: flex;
  gap: 5px;
  align-items: center;
  font-size: 13px;
  color: var(--muted);
}
.sufficient input {
  accent-color: var(--teal);
}
.target-row {
  border: 1px solid var(--line);
  border-radius: 12px;
  margin: 12px 0;
  padding: 16px;
}
.target-row strong {
  font-size: 22px;
  color: var(--teal);
  font-variant-numeric: tabular-nums;
}
.batch small {
  color: var(--muted);
  font-size: 12px;
}
.target-row p {
  margin: 5px 0;
  color: #32544c;
}
.target-row .gap {
  color: #934618;
}
.conditions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin: 12px 0;
  font-size: 12px;
  color: #4e627b;
}
.conditions span {
  background: #f1f5f9;
  padding: 4px 6px;
  border-radius: 5px;
}
.bottom {
  margin-top: 10px;
}
.batch .privacy {
  margin-top: 18px;
  font-size: 12px;
}
@media (max-width: 565px) {
  .batch-body {
    padding: 8px 14px;
  }
  .batch header {
    padding: 10px 14px;
  }
  .batch .summary {
    grid-template-columns: 1fr 1fr;
  }
  .batch .ji-inline {
    gap: 10px;
  }
  .target-row {
    padding: 14px;
  }
  .batch .ji-row {
    gap: 6px;
  }
  .batch .search {
    max-width: none;
  }
}
</style>
