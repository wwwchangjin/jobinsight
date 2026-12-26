<script setup lang="ts">
import { computed, ref } from 'vue'
import { api, apiError } from '../api'

const props = defineProps<{ scope: 'assessment' | 'plan'; recordId: string; title: string; disabled?: boolean }>()
const emit = defineEmits<{ removed: [id: string] }>()
const modal = ref<HTMLDialogElement>()
const name = computed(() => (props.scope === 'assessment' ? '评估' : '计划'))
const impact = ref<Awaited<ReturnType<typeof api.removalPreview>>>()
const error = ref('')
const removing = ref(false)
let request = 0

async function preview() {
  if (props.disabled || removing.value || modal.value?.open) return
  const ticket = ++request
  error.value = ''
  impact.value = undefined
  modal.value?.showModal()
  try {
    const result = await api.removalPreview(props.scope, props.recordId)
    if (ticket === request) impact.value = result
  } catch (e) {
    if (ticket === request) error.value = apiError(e)
  }
}
function cancel() {
  if (removing.value) return
  request++
  modal.value?.close()
}
async function remove() {
  if (removing.value || !impact.value || props.disabled) return
  const id = props.recordId
  removing.value = true
  try {
    await api.removeRecord(props.scope, id, impact.value.token)
    modal.value?.close()
    emit('removed', id)
  } catch (e) {
    error.value = apiError(e)
    impact.value = undefined
  } finally {
    removing.value = false
  }
}
</script>
<template>
  <button type="button" class="remove-link" :disabled="disabled || removing" @click="preview">
    删除{{ name }}
  </button>
  <dialog ref="modal" class="remove-dialog" aria-labelledby="remove-record-heading" @cancel.prevent="cancel">
    <h2 id="remove-record-heading">删除这份{{ name }}？</h2>
    <p class="record-name">{{ title }}</p>
    <p v-if="error" role="alert">{{ error }}</p>
    <template v-else-if="impact">
      <p v-if="impact.assessments">
        将删除本次评估、关联的 {{ impact.plans }} 份学习计划及 {{ impact.revisions }} 条修订记录。
      </p>
      <p v-else>将删除这份计划及 {{ impact.revisions }} 条修订记录。原评估和其他计划仍会保留。</p>
      <p class="important">{{ impact.plans ? '计划内的任务进度也会被清除。' : '' }}此操作无法撤销。</p>
    </template>
    <p v-else role="status">正在核对关联记录…</p>
    <div class="controls">
      <button type="button" autofocus :disabled="removing" @click="cancel">取消</button>
      <button v-if="impact" type="button" class="confirm" :disabled="disabled || removing" @click="remove">
        {{ removing ? '正在删除…' : '确认删除' }}
      </button>
    </div>
  </dialog>
</template>
<style scoped>
.remove-link {
  border: 0;
  background: transparent;
  padding: 8px;
  color: #a43f31;
  font-size: 14px;
  line-height: 1.4;
}
.remove-link:hover {
  text-decoration: underline;
}
.remove-dialog {
  width: min(420px, calc(100% - 32px));
  border: 1px solid var(--line);
  border-radius: 18px;
  color: var(--ink);
  background: #fff;
  margin: auto;
  padding: clamp(18px, 4vw, 30px);
  box-shadow: 0 20px 60px rgba(8, 37, 40, 0.14);
  overflow-wrap: anywhere;
}
.remove-dialog::backdrop {
  background: rgba(8, 30, 35, 0.48);
}
.remove-dialog h2 {
  margin: 0 0 12px;
  font-size: 21px;
}
.remove-dialog p {
  font-size: 14px;
  line-height: 1.75;
  margin: 10px 0;
}
.remove-dialog .record-name {
  font-weight: 650;
}
.remove-dialog .important,
.remove-dialog [role='alert'] {
  color: #963421;
}
.controls {
  display: flex;
  justify-content: flex-end;
  gap: 12px;
  margin-top: 22px;
}
.controls button {
  border: 1px solid var(--line);
  background: white;
  color: var(--ink);
  border-radius: 9px;
  padding: 9px 16px;
}
.controls .confirm {
  background: #a63a2a;
  color: white;
  border-color: #a63a2a;
}
</style>
