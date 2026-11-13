<script setup lang="ts">
import * as echarts from 'echarts/core'
import type { EChartsOption } from 'echarts'
import { BarChart, PieChart } from 'echarts/charts'
import { GridComponent, LegendComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'

const props = defineProps<{ option: EChartsOption }>()
echarts.use([BarChart, PieChart, GridComponent, LegendComponent, TooltipComponent, CanvasRenderer])
const root = ref<HTMLDivElement | null>(null)
let chart: echarts.ECharts | null = null
const render = () => chart?.setOption(props.option, true)
const resize = () => chart?.resize()

onMounted(() => {
  if (root.value) {
    chart = echarts.init(root.value)
    render()
    window.addEventListener('resize', resize)
  }
})
watch(() => props.option, render, { deep: true })
onBeforeUnmount(() => {
  window.removeEventListener('resize', resize)
  chart?.dispose()
})
</script>

<template>
  <div ref="root" class="chart-canvas" role="img" aria-label="招聘数据图表"></div>
</template>
