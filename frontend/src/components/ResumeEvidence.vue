<script setup lang="ts">
import { computed } from 'vue'
import type { Requirement, ResumeFacts } from '../insight'

const props = defineProps<{ matched: Requirement[]; facts?: ResumeFacts }>()
const groups = computed(() => {
  const parsed = new Map(props.facts?.skills.map((item) => [item.key, item]))
  const buckets: Record<string, { title: string; hint: string; items: string[] }> = {
    manual: { title: '手动补充', hint: '如已用于项目，确认正式投递的简历里也有这段经历。', items: [] },
    listed: { title: '找到技能名称', hint: '选一次真实经历，写清使用场景、你负责的步骤和交付成果。', items: [] },
    action: {
      title: '同句有行动描述',
      hint: '可补充可核实的结果，例如通过了哪些验收，或解决了什么问题。',
      items: [],
    },
    quantified: {
      title: '同句有行动和数字',
      hint: '核对数字与该技能的关系，说明统计口径和个人贡献。',
      items: [],
    },
  }
  for (const item of props.matched) {
    const source = parsed.get(item.key)
    const label = source ? item.name + ' · 第 ' + source.evidenceLine + ' 行' : item.name
    buckets[source?.evidence ?? 'manual'].items.push(label)
  }
  return Object.values(buckets).filter((group) => group.items.length > 0)
})
</script>
<template>
  <section class="evidence-check" v-if="matched.length">
    <h3>简历里的项目经历</h3>
    <p>按同一句里的技能、行动词和数量线索检查。请对照原文核实，结果不影响覆盖率。</p>
    <div v-for="group in groups" :key="group.title" class="evidence-row">
      <strong>{{ group.title }} · {{ group.items.length }} 项</strong>
      <div class="ji-chips">
        <span v-for="label in group.items" :key="label">{{ label }}</span>
      </div>
      <p>{{ group.hint }}</p>
    </div>
  </section>
</template>
<style scoped>
.evidence-check {
  margin: 18px 0;
  padding: 16px 18px;
  border: 1px solid var(--line);
  border-radius: 12px;
}
.evidence-check h3 {
  margin: 0;
  font-size: 15px;
}
.evidence-check p {
  margin: 6px 0;
  font-size: 13px;
}
.evidence-row {
  border-top: 1px solid var(--line);
  padding-top: 12px;
  margin-top: 12px;
}
.evidence-row strong {
  font-size: 14px;
}
.evidence-row .ji-chips {
  margin-top: 8px;
}
.evidence-row span {
  display: inline-block;
  padding: 3px 8px;
  border-radius: 6px;
  color: #2b565c;
  background: #edf6f5;
  overflow-wrap: anywhere;
  font-size: 12px;
}
</style>
