<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { apiError } from '../api'
import { insight, jobLink, resumeLink, type Associations, type Market, type Resource } from '../insight'
import { pct } from '../research'
import ResourceLinks from '../components/ResourceLinks.vue'
import Glyph from '../components/Glyph.vue'

const route = useRoute()
const router = useRouter()
const market = ref<Market>()
const data = ref<Associations>()
const resources = ref<Resource[]>([])
const loading = ref(true)
const error = ref('')
const query = ref('')
const second = ref('')
const occupation = computed(() => (typeof route.query.occupation === 'string' ? route.query.occupation : ''))
const focus = computed(() => data.value?.options.find((i) => i.key === data.value?.selected))
const other = computed(() => data.value?.related.find((i) => i.key === second.value))
const matches = computed(
  () => data.value?.jobs.filter((j) => !second.value || j.keys.includes(second.value)) ?? [],
)
const sorted = ref<'count' | 'lift'>('count')
const rows = computed(() =>
  [...(data.value?.related ?? [])].sort((a, b) => b[sorted.value] - a[sorted.value] || b.count - a.count),
)
const shortlist = computed(
  () => data.value?.options.filter((s) => s.name.toLowerCase().includes(query.value.toLowerCase())) ?? [],
)
const points = computed(() => {
  const items = rows.value.slice(0, 8)
  return items.map((s, i) => {
    const a = (i / items.length) * 2 * Math.PI - (items.length % 2 ? 0 : Math.PI / 2)
    return { ...s, x: 320 + Math.cos(a) * 213, y: 171 + Math.sin(a) * 126 }
  })
})
let version = 0
async function refresh() {
  const id = ++version
  loading.value = true
  error.value = query.value = second.value = ''
  resources.value = []
  try {
    const [all, result] = await Promise.all([
      market.value || insight.market(),
      insight.associations(
        typeof route.query.skill === 'string' ? route.query.skill : undefined,
        occupation.value || undefined,
      ),
    ])
    if (id !== version) return
    market.value = all
    data.value = result
    if (focus.value) {
      const name = focus.value.name
      const links = await insight.resources([name])
      if (id === version) resources.value = links[name]
    }
  } catch (e) {
    if (id === version) error.value = apiError(e)
  } finally {
    if (id === version) loading.value = false
  }
}
function change(skill?: string, filter = occupation.value) {
  void router.replace({ name: 'skills', query: { occupation: filter || undefined, skill: skill || undefined } })
}
function choose(key: string) {
  second.value = second.value === key ? '' : key
}
function brief(value: string) {
  return value.length > 12 ? value.slice(0, 11) + '…' : value
}
watch(
  () => route.fullPath,
  () => {
    if (route.name === 'skills') void refresh()
  },
  { immediate: true },
)
</script>
<template>
  <section class="page ji-page">
    <header class="ji-heading">
      <div>
        <h1>技能关联</h1>
        <p>选择一项技能，查看经常同时出现的能力组合和对应岗位。</p>
      </div>
      <select
        class="ji-field"
        aria-label="按方向筛选"
        :value="occupation"
        @change="change(undefined, ($event.target as HTMLSelectElement).value)"
      >
        <option value="">全部职业方向</option>
        <option v-for="c in market?.categories" :key="c.label">{{ c.label }}</option>
      </select>
    </header>
    <p v-if="error" role="alert" class="ji-error">
      {{ error }} <button class="ji-link" @click="refresh">重试</button>
    </p>
    <div v-if="loading && !data" class="ji-card ji-empty"><i class="ji-spinner" /> 正在构建关联…</div>
    <div class="skills-explorer" v-else-if="data" :aria-busy="loading">
      <aside class="ji-card skill-selector">
        <div class="ji-row">
          <h2>技能列表</h2>
          <span class="ji-pill neutral">{{ data.options.length }} 项</span>
        </div>
        <input class="ji-field" type="search" v-model="query" placeholder="筛选技能" aria-label="筛选技能" />
        <div class="scroll-list">
          <button
            v-for="s in shortlist"
            :key="s.key"
            :class="{ chosen: s.key === focus?.key }"
            @click="change(s.name)"
          >
            <span>{{ s.name }}</span
            ><b>{{ s.count }}</b>
          </button>
          <p v-if="!shortlist.length">未找到对应技能。</p>
        </div>
      </aside>
      <div class="ji-stack" v-if="focus">
        <article class="ji-card">
          <div class="ji-row">
            <div class="ji-inline">
              <span class="ji-icon"><Glyph name="graph" :size="22" /></span>
              <div>
                <h2>{{ focus.name }}</h2>
                <small
                  >{{ data.count }} / {{ data.total }} 个可评估岗位 · {{ pct(data.count, data.total) }}%</small
                >
              </div>
            </div>
            <div class="ji-tabs">
              <button :class="{ active: sorted === 'count' }" @click="sorted = 'count'">按共现数</button>
              <button :class="{ active: sorted === 'lift' }" @click="sorted = 'lift'">按提升度</button>
            </div>
          </div>
          <svg
            v-if="points.length"
            class="relationship"
            viewBox="0 0 640 342"
            aria-label="共现技能关系图，点击节点筛选岗位"
          >
            <ellipse cx="320" cy="171" rx="213" ry="126" stroke="#cfe3e1" stroke-dasharray="4 6" fill="none" />
            <line
              v-for="p in points"
              :key="p.key"
              x1="320"
              y1="171"
              :x2="p.x"
              :y2="p.y"
              :stroke="second === p.key ? '#138b7e' : '#bad9d6'"
              :stroke-width="1 + (6 * p.count) / data.count"
            />
            <circle cx="320" cy="171" r="57" fill="#e2f3ef" />
            <circle cx="320" cy="171" r="49" fill="#08776a" />
            <text x="320" y="168" fill="white" font-size="14">
              {{ brief(focus.name).length > 9 ? brief(focus.name).slice(0, 7) + '…' : focus.name }}
            </text>
            <text x="320" y="188" fill="#d5f6ef" font-size="12">{{ data.count }} 岗</text>
            <g
              v-for="p in points"
              :key="'n' + p.key"
              :transform="'translate(' + p.x + ',' + p.y + ')'"
              role="button"
              :aria-label="p.name + ' 共现 ' + p.count + ' 次'"
              tabindex="0"
              @click="choose(p.key)"
              @keydown.enter="choose(p.key)"
              @keydown.space.prevent="choose(p.key)"
              :class="{ hot: second === p.key }"
            >
              <title>{{ p.name }} · {{ p.count }} 岗</title>
              <rect x="-73" y="-23" width="146" height="46" rx="11" />
              <text x="0" y="-2" font-size="13" fill="#16463f">{{ brief(p.name) }}</text>
              <text x="0" y="15" fill="#607885" font-size="11">{{ p.count }} 岗 · {{ p.conditional }}%</text>
            </g>
          </svg>
          <p v-if="points.length" class="graph-note">
            连线越粗，共同出现的岗位越多。图中最多显示 8 项。选择节点或下表中的一行来筛选岗位。
          </p>
          <p v-else class="ji-note">当前范围内，这项技能没有其他共同出现的技能。</p>
          <div class="ji-table-wrap" v-if="rows.length">
            <table class="ji-table">
              <thead>
                <tr>
                  <th>关联技能</th>
                  <th>共现岗位</th>
                  <th>条件占比</th>
                  <th>提升度</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="row in rows"
                  :key="row.key"
                  :class="{ chosen: row.key === second }"
                  @click="choose(row.key)"
                >
                  <td>
                    <button class="ji-link" :aria-pressed="row.key === second">{{ row.name }}</button>
                  </td>
                  <td>{{ row.count }} <small v-if="row.count < 3"> · 样本少</small></td>
                  <td>{{ row.conditional }}%</td>
                  <td>{{ row.lift.toFixed(2) }} ×</td>
                </tr>
              </tbody>
            </table>
          </div>
          <details class="ji-details">
            <summary>如何理解条件占比和提升度？</summary>
            <p>
              条件占比为同时要求两项技能的岗位数除以要求
              {{ focus.name }} 的岗位数。提升度是条件占比与关联技能在全部可评估岗位中占比的比值。
            </p>
            <p>
              大于 1
              表示两项技能在当前样本里一起出现得更频繁。共现岗位较少时提升度可能很高，不能据此推断因果或学习收益。
            </p>
          </details>
        </article>
        <article class="ji-card">
          <div class="ji-row">
            <h2>{{ focus.name }}{{ other ? ' + ' + other.name : '' }} · {{ matches.length }} 岗</h2>
            <button class="ji-link" v-if="other" @click="second = ''">清除关联筛选</button>
          </div>
          <p v-if="other">
            在 {{ data.count }} 个要求 {{ focus.name }} 的岗位中，{{ other.count }} 个也要求
            {{ other.name }}。后者在全部 {{ data.total }} 个可评估岗位中出现 {{ other.total }} 次。
          </p>
          <div class="linked-jobs">
            <div v-for="j in matches" :key="j.source + j.id" class="ji-row">
              <div>
                <RouterLink :to="jobLink(j)" class="ji-link"
                  >{{ j.title }} <Glyph name="arrow" :size="15"
                /></RouterLink>
                <p>{{ j.company }} · {{ j.city }} · {{ j.salary || '薪资未标注' }}</p>
              </div>
              <RouterLink class="ji-btn" :to="resumeLink(j)">匹配简历</RouterLink>
            </div>
          </div>
        </article>
        <article class="ji-card">
          <div class="ji-row">
            <h2>学习 {{ focus.name }}</h2>
            <RouterLink
              class="ji-link"
              :to="{ name: 'ask', query: { skill: focus.name, occupation: occupation || undefined } }"
              >向岗位库提问 <Glyph name="arrow" :size="15"
            /></RouterLink>
          </div>
          <ResourceLinks :items="resources" />
        </article>
      </div>
      <div v-else class="ji-card ji-empty">
        当前条件没有合格技能。<button class="ji-link" @click="change(undefined, '')">返回全部方向</button>
      </div>
    </div>
  </section>
</template>
<style scoped>
.ji-heading select {
  width: auto;
  min-width: 160px;
}
.skills-explorer {
  display: grid;
  grid-template-columns: minmax(223px, 0.8fr) minmax(0, 2.8fr);
  gap: 19px;
  align-items: start;
}
.skill-selector {
  position: sticky;
  top: 84px;
  padding: 18px;
}
.skill-selector .ji-field {
  margin: 16px 0 10px;
}
.scroll-list,
.linked-jobs,
.ji-table-wrap {
  overflow: auto;
  scrollbar-width: thin;
  max-height: 460px;
}
.scroll-list {
  max-height: calc(100vh - 266px);
}
.scroll-list button {
  display: flex;
  gap: 8px;
  align-items: center;
  justify-content: space-between;
  text-align: left;
  font-size: 13px;
  width: 100%;
  padding: 11px 12px;
  background: none;
  border: 0;
  border-radius: 8px;
  overflow-wrap: anywhere;
}
.scroll-list button b {
  color: var(--muted);
  font-size: 12px;
}
.scroll-list button:hover {
  background: #f4f8fa;
}
.scroll-list button.chosen,
.ji-table tr.chosen td {
  background: #e8f6f2;
  color: var(--teal);
}
.scroll-list button.chosen {
  font-weight: 600;
}
.relationship {
  width: 100%;
  max-height: 425px;
  display: block;
  margin: 18px auto 9px;
  background: radial-gradient(#cad9db66 0.85px, transparent 0.85px);
  background-size: 17px 17px;
  border-radius: 12px;
}
.relationship text {
  text-anchor: middle;
  font-weight: 600;
}
.relationship g {
  cursor: pointer;
}
.relationship g rect {
  stroke: #cddee0;
  fill: white;
}
.relationship g:hover rect,
.relationship g.hot rect {
  fill: #e3f5f1;
  stroke: var(--teal);
  stroke-width: 1.4;
}
.graph-note {
  text-align: center;
  font-size: 12px;
}
.ji-table-wrap {
  max-height: 318px;
}
.ji-table tr {
  cursor: pointer;
}
.linked-jobs {
  margin-top: 16px;
}
.linked-jobs > .ji-row {
  border-top: 1px solid var(--line);
  padding: 13px 8px;
}
.linked-jobs .ji-link {
  font-size: 14px;
}
.linked-jobs p {
  margin: 3px 0 0;
  font-size: 12px;
}
.ji-table td:first-child {
  max-width: 270px;
  white-space: normal;
}
.ji-table .ji-link {
  text-align: left;
  overflow-wrap: anywhere;
}
@media (max-width: 1050px) {
  .skills-explorer {
    grid-template-columns: minmax(0, 1fr);
  }
  .skill-selector {
    position: static;
  }
  .scroll-list {
    display: flex;
    flex-wrap: wrap;
    max-height: 125px;
    gap: 5px;
  }
  .scroll-list button {
    width: auto;
    background: #f4f7fa;
    padding: 7px 10px;
  }
}
@media (max-width: 620px) {
  .relationship {
    display: none;
  }
  .graph-note {
    font-size: 0;
    margin: 7px 0;
  }
  .graph-note::after {
    content: '点选关联技能，查看两项技能共同出现的岗位。';
    font-size: 12px;
  }
  .ji-table th,
  .ji-table td {
    padding: 10px 7px;
    font-size: 12px;
  }
}
</style>
