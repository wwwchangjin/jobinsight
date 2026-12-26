<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref } from 'vue'
import { apiError } from '../api'
import { insight, type PersonalTarget, type TargetHint, type TargetSkill } from '../insight'
import Glyph from './Glyph.vue'

const props = defineProps<{ categories: string[] }>()
const emit = defineEmits<{ confirm: [PersonalTarget, TargetHint[]] }>()
const dialog = ref<HTMLDialogElement>()
const title = ref('')
const category = ref<string | null>(null)
const description = ref('')
const review = ref(false)
const missing = ref('')
const kind = ref<TargetSkill['type']>('professional')
const education = ref('未标注')
const experience = ref('未标注')
const experienceChoices = computed(() => [
  ...new Set([
    '未标注',
    '经验不限',
    '在校 / 应届',
    '1 年以内',
    '1 年以上',
    '1–3 年',
    '2 年以上',
    '3 年以上',
    '3–5 年',
    '5 年以上',
    '5–10 年',
    '10 年以上',
    experience.value,
  ]),
])
const error = ref('')
const hints = ref<(TargetHint & { checked: boolean })[]>([])
const included = computed(() => hints.value.filter((hint) => hint.checked))
const truncated = ref(false)
const busy = ref(false)
let request: AbortController | undefined
function open(previous?: PersonalTarget, evidence: TargetHint[] = [], occupation?: string) {
  title.value = previous?.title ?? ''
  category.value = previous?.category ?? occupation ?? null
  education.value = previous?.education ?? '未标注'
  experience.value = previous?.experience ?? '未标注'
  hints.value = evidence.map((skill) => ({
    ...skill,
    checked: !!previous?.skills.some((s) => s.name === skill.name),
  }))
  truncated.value = false
  kind.value = 'professional'
  missing.value = description.value = error.value = ''
  review.value = !!previous
  dialog.value?.showModal()
  void nextTick(() => {
    if (dialog.value) dialog.value.scrollTop = 0
  })
}
defineExpose({ open })
function pasteAgain() {
  review.value = false
  error.value = ''
}

function close() {
  request?.abort()
  description.value = ''
  hints.value = []
  busy.value = false
  dialog.value?.close()
}
onBeforeUnmount(() => request?.abort())
function example() {
  title.value = '数据应用开发工程师'
  if (props.categories.includes('软件开发')) category.value = '软件开发'
  description.value =
    '任职要求：本科及以上，1–3 年开发经验。\n掌握 Python、SQL 和 Git，熟悉 Docker 部署。能够使用 FastAPI 构建应用，重视团队协作。\n使用过 Redis 者优先。'
}
async function parse() {
  if (busy.value || !description.value.trim()) return
  busy.value = true
  const task = (request = new AbortController())
  error.value = ''
  try {
    const result = await insight.previewTarget(description.value, task.signal)
    if (task.signal.aborted) return
    description.value = ''
    education.value = result.education
    experience.value = result.experience
    hints.value = result.skills.map((skill) => ({ ...skill, checked: !skill.optional }))
    truncated.value = result.truncated
    review.value = true
  } catch (e) {
    if (!task.signal.aborted) error.value = apiError(e)
  } finally {
    if (request === task) busy.value = false
  }
}
function safe(value: string) {
  return (
    value.length <= 100 &&
    !/@|[<>]|(?:\d[ -]?){7}|(?:https?|file|javascript|data):|(?:密码|微信|手机|邮箱|电话|QQ)(?:号|号码)?\s*[:：]?\s*[a-z0-9_-]{3,}|\bsk-[a-z0-9-]{6,}/i.test(
      value.normalize('NFKC'),
    )
  )
}
function add() {
  error.value = ''
  const values = missing.value
    .split(/[,;，；、\n]+/)
    .map((s) => s.normalize('NFKC').trim())
    .filter(Boolean)
  if (!values.every(safe) || hints.value.length + values.length > 60) {
    error.value = '每项技能最多 100 字，不能包含联系方式和链接。最多核对 60 项。'
    return
  }
  for (const name of values) {
    const existing = hints.value.find((hint) => hint.name.toLowerCase() === name.toLowerCase())
    if (existing) existing.checked = true
    else
      hints.value.push({
        name,
        key: name.toLowerCase(),
        type: kind.value,
        checked: true,
        quote: '',
        optional: false,
      })
  }
  missing.value = ''
}
function confirm() {
  if (missing.value.trim()) {
    add()
    if (error.value) return
  }
  if (!title.value.trim() || !safe(title.value)) {
    error.value = '请填写岗位名称，去掉联系方式和网址。'
    return
  }
  if (!included.value.length) {
    error.value = '至少勾选一项岗位要求。'
    return
  }
  emit(
    'confirm',
    {
      title: title.value.trim(),
      category: category.value,
      education: education.value,
      experience: experience.value,
      skills: included.value.map(({ name, type }) => ({ name, type })),
    },
    hints.value.map(({ checked, ...item }) => item),
  )
  close()
}
</script>
<template>
  <dialog
    ref="dialog"
    class="target-editor"
    aria-labelledby="custom-title"
    @cancel.prevent="close"
    @click.self="close"
  >
    <div class="editor-body">
      <div class="ji-row">
        <h2 id="custom-title">{{ review ? '核对岗位要求' : '自定义岗位' }}</h2>
        <button class="ji-btn icon" aria-label="关闭岗位编辑" @click="close"><Glyph name="close" /></button>
      </div>
      <p>仅用于本次匹配。请使用有权处理的岗位信息，去掉姓名、联系方式和内部信息。</p>
      <div class="pair">
        <label
          >岗位名称<input
            class="ji-field"
            v-model.trim="title"
            maxlength="100"
            placeholder="例如 Python 工程师"
            :disabled="busy"
        /></label>
        <label
          >参考方向<select v-model="category" class="ji-field" :disabled="busy">
            <option :value="null">不参考其他岗位</option>
            <option v-for="item in categories" :key="item">{{ item }}</option>
          </select></label
        >
      </div>
      <template v-if="!review">
        <label
          >岗位描述<textarea
            class="ji-field"
            v-model="description"
            rows="7"
            maxlength="16000"
            :disabled="busy"
            placeholder="粘贴岗位职责、任职条件和加分项。系统会提取技能、学历和经验要求。"
          />
        </label>
        <div class="ji-row">
          <button class="ji-link" :disabled="busy" @click="example">填入示例岗位</button>
          <small>{{ description.length.toLocaleString() }} / 16,000 字</small>
        </div>
      </template>
      <template v-else>
        <div class="pair">
          <label
            >学历要求<select v-model="education" class="ji-field">
              <option
                v-for="d in ['未标注', '学历不限', '高中', '中专', '大专', '本科', '硕士', '博士']"
                :key="d"
              >
                {{ d }}
              </option>
            </select></label
          >
          <label
            >经验要求<select v-model="experience" class="ji-field">
              <option v-for="e in experienceChoices" :key="e">{{ e }}</option>
            </select></label
          >
        </div>
        <div class="ji-row">
          <h3>计入匹配的技能 · {{ included.length }}</h3>
          <button class="ji-link" @click="pasteAgain">重新粘贴</button>
        </div>
        <p>仅为初步识别，加分项默认未勾选。请对照原文件或引文，核对技能类型和取舍。</p>
        <p class="ji-note" v-if="truncated">仅显示前 60 项，请缩短描述或合并相似要求。</p>
        <div v-for="hint in hints" :key="hint.name" class="hint-line">
          <label
            ><input type="checkbox" v-model="hint.checked" :aria-label="'计入 ' + hint.name" />
            <span
              ><b>{{ hint.name }}</b
              ><small v-if="hint.optional">加分项</small
              ><em>{{
                hint.sourceRow ? '岗位表第 ' + hint.sourceRow + ' 条' : hint.quote || '手动添加'
              }}</em></span
            ></label
          >
          <select
            class="ji-field"
            v-model="hint.type"
            :disabled="!hint.checked"
            :aria-label="hint.name + ' 技能类型'"
          >
            <option value="professional">专业技能</option>
            <option value="soft">通用能力</option>
          </select>
        </div>
        <p v-if="!hints.length" class="ji-note">未发现已知技能。可以手动补充你要对照的岗位要求。</p>
        <form @submit.prevent="add" class="editor-add">
          <input
            class="ji-field"
            aria-label="补充岗位技能"
            v-model="missing"
            placeholder="补充技能，用逗号分开"
          />
          <select class="ji-field" v-model="kind" aria-label="补充技能类型">
            <option value="professional">专业技能</option>
            <option value="soft">通用能力</option>
          </select>
          <button class="ji-btn" :disabled="!missing.trim()">添加</button>
        </form>
      </template>
      <p v-if="error" role="alert" class="ji-error">{{ error }}</p>
      <div class="editor-actions">
        <small>岗位正文不入库，主库统计不受影响。</small>
        <button v-if="!review" class="ji-btn primary" @click="parse" :disabled="busy || !description.trim()">
          {{ busy ? '识别中…' : '提取岗位要求' }}<Glyph name="arrow" :size="15" />
        </button>
        <button v-else class="ji-btn primary" @click="confirm" :disabled="!included.length && !missing.trim()">
          确认岗位要求
        </button>
      </div>
    </div>
  </dialog>
</template>
<style scoped>
.target-editor {
  width: min(670px, 94vw);
  border: 0;
  padding: 0;
  color: var(--ink);
  margin: auto;
  max-height: 90dvh;
  background: white;
  border-radius: 18px;
  box-shadow: 0 22px 80px #18364726;
}
.target-editor::backdrop {
  background: #12283380;
}
.editor-body {
  padding: clamp(16px, 3vw, 28px);
}
.editor-body h2,
.editor-body h3 {
  margin: 0;
}
.editor-body p {
  margin: 8px 0 15px;
  color: var(--muted);
  font-size: 13px;
  line-height: 1.7;
}
.editor-body small,
em {
  color: var(--muted);
  font-size: 12px;
  font-weight: 400;
  line-height: 1.55;
  font-style: normal;
}
.editor-body .ji-error {
  color: #973232;
}
.editor-body .icon {
  padding: 6px;
  min-height: 32px;
}
.pair {
  display: grid;
  gap: 12px;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  margin-bottom: 18px;
}
.editor-body label {
  font-size: 13px;
  font-weight: 600;
  display: grid;
  gap: 7px;
  min-width: 0;
}
.editor-body .ji-field {
  font-size: 13px;
  font-weight: 400;
  min-width: 0;
}
.editor-body textarea {
  resize: vertical;
  line-height: 1.7;
  margin-bottom: 10px;
}
.hint-line,
.hint-line label,
.editor-add,
.editor-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}
.hint-line {
  padding: 10px 0;
  border-top: 1px solid var(--line);
  justify-content: space-between;
}
.hint-line label {
  cursor: pointer;
  align-items: flex-start;
  overflow-wrap: anywhere;
}
.hint-line small {
  margin-left: 6px;
  background: #fff2d7;
  color: #936222;
  border-radius: 4px;
  padding: 1px 4px;
}
.hint-line em {
  display: block;
  margin-top: 4px;
}
.hint-line input {
  accent-color: var(--teal);
  flex-shrink: 0;
  width: 16px;
  height: 16px;
  margin: 1px 0;
}
.hint-line select,
.editor-add select {
  flex: none;
  width: 112px;
  padding: 7px;
}
.editor-add {
  margin-top: 12px;
}
.editor-add button {
  white-space: nowrap;
}
.editor-actions {
  margin-top: 20px;
  justify-content: space-between;
  flex-wrap: wrap;
}
@media (max-width: 530px) {
  .pair {
    grid-template-columns: 1fr;
  }
  .editor-add {
    flex-wrap: wrap;
  }
  .editor-add select,
  .editor-actions button {
    flex: 1;
  }
  .editor-actions button {
    min-width: 150px;
  }
  .hint-line select {
    width: 92px;
    padding: 5px;
  }
}
</style>
