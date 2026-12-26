<script setup lang="ts">
import { computed } from 'vue'
import { fmt, pct } from '../research'
import type { DistributionItem } from '../types'
const props = defineProps<{ title: string; unit: string; values: DistributionItem[]; detail: string }>()
const colors = [
  '#108578',
  '#6d94d3',
  '#f1aa61',
  '#86c5ba',
  '#8d83cb',
  '#abd1ed',
  '#da877e',
  '#82939e',
  '#b3c78e',
  '#6b90a1',
]
const sum = computed(() => props.values.reduce((n, v) => n + v.count, 0))
const arcs = computed(() => {
  let angle = 0
  return props.values.map((v, i) => {
    const length = (v.count / Math.max(1, sum.value)) * 100
    const row = {
      ...v,
      length: Math.max(0.04, length - Math.min(0.6, length * 0.18)),
      offset: angle,
      color: colors[i % colors.length],
    }
    angle += length
    return row
  })
})
</script>
<template>
  <article class="ji-card distribution-card">
    <h2>{{ title }}</h2>
    <div v-if="sum" class="donut-row">
      <div class="donut-ring">
        <svg viewBox="0 0 120 120" aria-hidden="true">
          <circle
            v-for="s in arcs"
            :key="s.label"
            cx="60"
            cy="60"
            r="50"
            fill="none"
            :stroke="s.color"
            pathLength="100"
            :stroke-dasharray="s.length + ' 100'"
            :stroke-dashoffset="-s.offset"
            stroke-width="14"
            transform="rotate(-90 60 60)"
          />
        </svg>
        <div>
          <b>{{ fmt(sum) }}</b
          ><small>{{ unit }}</small>
        </div>
      </div>
      <div class="ring-list">
        <div
          v-for="s in arcs"
          :key="s.label"
          :title="s.label + ' · ' + s.count + ' · ' + pct(s.count, sum) + '%'"
        >
          <i :style="{ background: s.color }"></i><span>{{ s.label }}</span
          ><b>{{ s.count }}</b
          ><small>{{ pct(s.count, sum) }}%</small>
        </div>
      </div>
    </div>
    <div class="ji-empty" v-else>暂无可用数据</div>
    <p>{{ detail }}</p>
  </article>
</template>
<style scoped>
.distribution-card {
  container-type: inline-size;
  display: flex;
  flex-direction: column;
}
.donut-row {
  display: grid;
  grid-template-columns: 38% minmax(0, 1fr);
  align-items: center;
  gap: 20px;
  margin: 16px 0 11px;
  flex: 1;
}
.donut-ring {
  position: relative;
  max-width: 178px;
  aspect-ratio: 1;
  justify-self: center;
  width: 100%;
}
.donut-ring div {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-direction: column;
}
.donut-ring b {
  font-size: clamp(20px, 7cqw, 28px);
  line-height: 1.2;
}
.donut-ring small {
  padding-top: 3px;
}
.ring-list {
  overflow: auto;
  max-height: 225px;
  scrollbar-width: thin;
  padding-right: 6px;
}
.ring-list div {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 0;
  font-size: 12px;
}
.ring-list b {
  margin-left: auto;
}
.ring-list i {
  width: 8px;
  height: 8px;
  display: inline-block;
  border-radius: 3px;
  flex: none;
}
.ring-list small {
  width: 42px;
  text-align: right;
}
.distribution-card p {
  font-size: 12px;
  margin: 0;
  border-top: 1px solid var(--line);
  padding-top: 12px;
}
@container (max-width:365px) {
  .donut-row {
    grid-template-columns: 1fr;
    gap: 13px;
  }
  .donut-ring {
    max-width: 135px;
  }
  .ring-list {
    max-height: 185px;
  }
}
</style>
