<script setup lang="ts">
import { computed, ref } from 'vue'

export interface TagOption {
  key: string
  label: string
  meta?: string
}

const props = withDefaults(defineProps<{
  modelValue: string[]
  options: TagOption[]
  max?: number
  placeholder?: string
  hot?: TagOption[]
  disabled?: boolean
}>(), {
  max: 5,
  placeholder: '搜索…',
  hot: () => [],
  disabled: false,
})

const emit = defineEmits<{ (event: 'update:modelValue', value: string[]): void }>()

const query = ref('')
const open = ref(false)

const selected = computed(() => props.modelValue.map((key) => {
  const option = props.options.find((item) => item.key === key)
  return option ?? { key, label: key }
}))

const available = computed(() => {
  const term = query.value.trim().toLowerCase()
  return props.options
    .filter((option) => !props.modelValue.includes(option.key))
    .filter((option) => !term
      || option.label.toLowerCase().includes(term)
      || (option.meta ?? '').toLowerCase().includes(term))
    .slice(0, 40)
})

function toggle(key: string): void {
  if (props.disabled) return
  if (props.modelValue.includes(key)) {
    emit('update:modelValue', props.modelValue.filter((item) => item !== key))
    return
  }
  if (props.modelValue.length >= props.max) return
  emit('update:modelValue', [...props.modelValue, key])
  query.value = ''
}

function remove(key: string): void {
  emit('update:modelValue', props.modelValue.filter((item) => item !== key))
}

function chooseFirst(): void {
  const first = available.value[0]
  if (first) toggle(first.key)
}

function closeSoon(): void {
  window.setTimeout(() => { open.value = false }, 150)
}
</script>

<template>
  <div class="tag-select">
    <div :class="['tag-select-box', { disabled }]">
      <span v-for="item in selected" :key="item.key" class="tag-pill">
        {{ item.label }}
        <button type="button" :aria-label="`移除 ${item.label}`" @click="remove(item.key)">×</button>
      </span>
      <input
        v-model="query"
        :placeholder="selected.length ? '继续添加…' : placeholder"
        :disabled="disabled || modelValue.length >= max"
        role="combobox"
        :aria-expanded="open"
        @focus="open = true"
        @blur="closeSoon"
        @keydown.enter.prevent="chooseFirst"
        @keydown.esc="open = false"
      />
    </div>

    <div v-if="open && !disabled" class="tag-select-menu" role="listbox">
      <p v-if="!available.length" class="tag-select-empty">
        {{ options.length ? '没有匹配项' : '暂无选项' }}
      </p>
      <button
        v-for="option in available"
        :key="option.key"
        type="button"
        class="tag-option"
        role="option"
        @mousedown.prevent="toggle(option.key)"
      >
        <span>{{ option.label }}</span>
        <small v-if="option.meta">{{ option.meta }}</small>
      </button>
    </div>

    <div v-if="hot.length" class="hot-chips">
      <span class="hot-label">常用</span>
      <button
        v-for="item in hot.filter((option) => !modelValue.includes(option.key))"
        :key="item.key"
        type="button"
        class="hot-chip"
        :disabled="disabled || modelValue.length >= max"
        @click="toggle(item.key)"
      >
        {{ item.label }}
      </button>
    </div>

    <p class="tag-select-limit">{{ modelValue.length }}/{{ max }} 已选</p>
  </div>
</template>
