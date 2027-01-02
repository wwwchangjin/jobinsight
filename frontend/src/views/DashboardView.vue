<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { insight, type Market } from '../insight'
import { apiError } from '../api'
import { fmt, pct } from '../research'
import DistributionCard from '../components/DistributionCard.vue'
import Glyph from '../components/Glyph.vue'

const route = useRoute()
const router = useRouter()
const full = ref<Market>()
const scoped = ref<Market>()
const city = computed(() => (typeof route.query.city === 'string' ? route.query.city : ''))
const group = computed(() => (typeof route.query.occupation === 'string' ? route.query.occupation : ''))
const skillType = ref<'professional' | 'soft'>('professional')
const metric = ref<'salary' | 'jobs'>('salary')
const loading = ref(true)
const error = ref('')
const skills = computed(() => scoped.value?.demand.filter((s) => s.type === skillType.value) ?? [])
const top = computed(() => skills.value.slice(0, 8))
const groups = computed(() =>
  [...(full.value?.categories ?? [])].sort((a, b) =>
    metric.value === 'salary' ? (b.mid ?? 0) - (a.mid ?? 0) : b.total - a.total || b.assessable - a.assessable,
  ),
)
const ceiling = computed(() =>
  Math.max(5000, Math.ceil(Math.max(0, ...groups.value.map((g) => g.p75 ?? g.mid ?? 0)) / 5000) * 5000),
)
const maxJobs = computed(() => Math.max(1, ...groups.value.map((g) => g.total)))
const filters = computed(() => ({ occupation: group.value || undefined, city: city.value || undefined }))
const metrics = computed(() => {
  const r = scoped.value
  if (!r) return []
  return [
    {
      name: '收录岗位',
      value: fmt(r.total),
      note: r.categories.length + ' 个方向 · ' + r.cities.length + ' 个城市',
      icon: 'job',
      color: 'blue',
      to: { name: 'jobs', query: filters.value },
    },
    {
      name: '可匹配岗位',
      value: fmt(r.assessable),
      note: '占收录岗位 ' + pct(r.assessable, r.total) + '%',
      icon: 'target',
      color: '',
      to: { name: 'jobs', query: { ...filters.value, assessable: '1' } },
    },
    {
      name: '已识别技能',
      value: fmt(r.skills),
      note: fmt(r.pairs) + ' 对岗位与技能',
      icon: 'graph',
      color: 'violet',
      to: { name: 'skills', query: { occupation: group.value || undefined } },
    },
    {
      name: '月薪中位数',
      value: r.mid ? '¥' + fmt(r.mid) : '—',
      note: '基于 ' + fmt(r.monthly) + ' 个有效月薪区间',
      icon: 'coins',
      color: 'amber',
      to: { name: 'jobs', query: { ...filters.value, sort: 'salary' } },
    },
  ]
})
const cities = ref<Market['cities']>([])
const userDemo = computed(() => full.value?.datasets.includes('synthetic_demo'))
const licensePending = computed(() => full.value?.datasets.includes('real_pending_authorization'))
function change(c: string, g: string) {
  void router.replace({ name: 'dashboard', query: { city: c || undefined, occupation: g || undefined } })
}
function linkSkill(name: string, category = group.value) {
  if (city.value)
    return { name: 'jobs', query: { ...filters.value, skill: name, occupation: category || undefined } }
  return { name: 'skills', query: { occupation: category || undefined, skill: name } }
}
let ticket = 0
async function load() {
  const rev = ++ticket
  loading.value = true
  error.value = ''
  try {
    const all = await insight.market()
    const [base, filtered] = await Promise.all([
      city.value ? insight.market(undefined, city.value) : all,
      group.value ? insight.market(group.value, city.value || undefined) : null,
    ])
    if (rev !== ticket) return
    cities.value = all.cities
    full.value = base
    scoped.value = filtered || base
  } catch (e) {
    if (rev === ticket) error.value = apiError(e)
  } finally {
    if (rev === ticket) loading.value = false
  }
}
watch(
  () => route.fullPath,
  () => {
    if (route.name === 'dashboard') void load()
  },
  { immediate: true },
)
</script>

<template>
  <section class="page ji-page dashboard" :aria-busy="loading">
    <header class="ji-heading">
      <div>
        <h1>岗位市场概览</h1>
        <p v-if="userDemo">当前为合成演示库，数据仅用于体验分析和匹配功能。</p>
        <p v-else-if="licensePending">基于已收录的招聘样本，来源许可待确认，仅供本地分析。</p>
        <p v-else>关注岗位需求、薪资分布和技能差距。</p>
      </div>
      <div class="ji-chips">
        <select
          v-if="cities.length > 1"
          :value="city"
          class="ji-field"
          aria-label="按城市筛选"
          @change="change(($event.target as HTMLSelectElement).value, '')"
        >
          <option value="">全部城市</option>
          <option v-for="item in cities" :key="item.label">{{ item.label }}</option>
        </select>
        <select
          :value="group"
          class="ji-field"
          aria-label="按方向筛选"
          @change="change(city, ($event.target as HTMLSelectElement).value)"
        >
          <option value="">全部方向</option>
          <option v-for="item in full?.categories" :key="item.label">{{ item.label }}</option>
        </select>

      </div>
    </header>
    <div class="ji-error" v-if="error" role="alert">
      {{ error }} <button class="ji-link" @click="load">重试</button>
    </div>
    <div class="ji-card ji-empty" v-if="loading && !full"><i class="ji-spinner" />正在汇总岗位…</div>
    <template v-else-if="full && scoped">
      <div v-if="group || city" class="filter-banner">
        正在查看 {{ [city, group].filter(Boolean).join(' · ')
        }}<button class="ji-link" @click="change('', '')">重置筛选 <Glyph name="close" :size="14" /></button>
      </div>
      <div class="market-hero">
        <div class="hero-copy">
          <span class="hero-label"><i></i> {{ city || '全部城市' }} · {{ group || '全部职业方向' }}</span>
          <RouterLink class="hero-number" :to="metrics[0].to">{{metrics[0].value}} <span>个岗位</span></RouterLink>
          <p>{{metrics[0].note}}</p>
          <RouterLink class="hero-cta" to="/resume">匹配我的简历 <Glyph name="arrow" :size="16"/></RouterLink>
        </div>
        <div class="hero-deck">
          <RouterLink v-for="(m,i) in metrics.slice(1)" :key="m.name" class="stat-tile" :to="m.to">
            <span class="tile-index">0{{i+1}} <Glyph name="arrow" :size="17"/></span>
            <Glyph :name="m.icon" :size="25" />
            <span class="tile-name">{{m.name}}</span>
            <strong>{{m.value}}</strong>
            <small>{{m.note}}</small>
          </RouterLink>
        </div>
      </div>
      <div v-if="!scoped.total" class="ji-card ji-empty">
        当前范围没有岗位。<button class="ji-link" @click="change('', '')">清除筛选</button>
      </div>
      <div v-else class="ji-stack">
        <div class="chart-pair">
          <article class="ji-card salary-figure">
            <div class="ji-row">
              <h2>职业方向对比</h2>
              <div class="ji-tabs">
                <button :class="{ active: metric === 'salary' }" @click="metric = 'salary'">月薪</button>
                <button :class="{ active: metric === 'jobs' }" @click="metric = 'jobs'">岗位量</button>
              </div>
            </div>
            <div v-if="metric === 'salary'" class="chart-legend">
              <span><i class="median-dot"></i>中位数</span><span><i class="range-line"></i>中间 50% 的样本</span>
              <span>单位 · 元 / 月</span>
            </div>
            <div v-else class="chart-legend">
              <span><i class="range-line"></i>全部岗位</span
              ><span><i class="range-line focus"></i>可匹配岗位</span>
            </div>
            <div class="salary-chart" v-if="groups.length">
              <button
                v-for="c in groups"
                :key="c.label"
                :class="{ selected: group === c.label }"
                @click="change(city, group === c.label ? '' : c.label)"
                :title="
                  c.label +
                  ' · ' +
                  (metric === 'salary'
                    ? c.monthly +
                      ' 条月薪样本' +
                      (c.p25 ? ' · 中间区间 ' + fmt(c.p25) + '–' + fmt(c.p75 || 0) + ' 元' : '')
                    : c.assessable + ' 个可评估岗位')
                "
              >
                <span>{{ c.label }}</span>
                <div class="interval" v-if="metric === 'salary'">
                  <i
                    v-if="c.p25 && c.p75"
                    class="salary-range"
                    :style="{
                      left: (c.p25 / ceiling) * 100 + '%',
                      width: ((c.p75 - c.p25) / ceiling) * 100 + '%',
                    }"
                  ></i>
                  <i v-if="c.mid" class="salary-dot" :style="{ left: (c.mid / ceiling) * 100 + '%' }"></i>
                </div>
                <div class="interval bars" v-else>
                  <i :style="{ width: (c.total / maxJobs) * 100 + '%' }"></i
                  ><i :style="{ width: (c.assessable / maxJobs) * 100 + '%' }"></i>
                </div>
                <b>{{ metric === 'salary' ? (c.mid ? fmt(c.mid) : '—') : c.total }}</b>
              </button>
              <div class="axis">
                <span v-for="i in 5" :key="i">{{
                  metric === 'salary' ? (ceiling * (i - 1)) / 4000 + 'k' : Math.round((maxJobs * (i - 1)) / 4)
                }}</span>
              </div>
            </div>
            <p class="plot-note">
              {{
                metric === 'salary'
                  ? '按月薪区间中点统计。少于 4 个有效样本时只标中位数。'
                  : '深色部分有可用于简历匹配的技能。'
              }}点选方向筛选全页。
            </p>
          </article>
          <article class="ji-card skill-ranking">
            <div class="ji-row">
              <h2>技能需求排行</h2>
              <div class="ji-tabs">
                <button :class="{ active: skillType === 'professional' }" @click="skillType = 'professional'">
                  专业技能
                </button>
                <button :class="{ active: skillType === 'soft' }" @click="skillType = 'soft'">通用能力</button>
              </div>
            </div>
            <div class="chart-legend">
              <span>{{ group || '全部方向' }} · {{ scoped.assessable }} 个可评估岗位</span><span>岗位数</span>
            </div>
            <div class="skill-board" :class="{soft:skillType==='soft'}">
              <RouterLink
                v-for="(s, i) in top"
                :key="s.key"
                :to="linkSkill(s.name)"
                :title="s.name + ' · ' + pct(s.count, scoped.assessable) + '%'"
              >
                <span>{{ String(i + 1).padStart(2, '0') }}</span
                ><b>{{ s.name }}</b>
                <div><i :style="{ width: (s.count / top[0].count) * 100 + '%' }"></i></div>
                <strong>{{ s.count }}</strong>
              </RouterLink>
              <p v-if="!top.length" class="ji-empty">暂无可用的技能证据。</p>
            </div>
            <div class="ji-row plot-note">
              <span>每项技能在同一岗位只计一次</span
              ><RouterLink class="ji-link" :to="{ name: 'skills', query: { occupation: group || undefined } }"
                >技能关联 <Glyph name="arrow" :size="14"
              /></RouterLink>
            </div>
          </article>
        </div>
        <div class="distribution-grid">
          <DistributionCard
            title="学历要求"
            unit="个岗位"
            :values="scoped.education"
            detail="标注冲突单列，未标注与学历不限分别统计。"
          />
          <DistributionCard
            title="工作经验"
            unit="个岗位"
            :values="scoped.experience"
            detail="按原始经验区间分组，单独保留在校和应届岗位。"
          />
          <DistributionCard
            title="技能类别"
            unit="对岗位与技能"
            :values="scoped.skillGroups"
            detail="同一岗位可涉及不同技能，按岗位和技能组合计数。"
          />
        </div>
        <article class="ji-card occupation-table">
          <div class="ji-row">
            <h2>各方向的专业技能</h2>
            <RouterLink class="ji-link" :to="{ name: 'jobs', query: filters }"
              >打开岗位库 <Glyph name="arrow" :size="15"
            /></RouterLink>
          </div>
          <p>按出现岗位数列出前五项，点击名称查看对应技能或职业。小样本容易出现并列。</p>
          <div class="ji-table-wrap">
            <table class="ji-table">
              <thead>
                <tr>
                  <th>方向</th>
                  <th>可匹配 / 收录</th>
                  <th>有效月薪样本</th>
                  <th>专业技能 · 岗位数</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="c in scoped.categories" :key="c.label">
                  <td>
                    <RouterLink
                      class="ji-link"
                      :to="{ name: 'jobs', query: { ...filters, occupation: c.label } }"
                      >{{ c.label }}</RouterLink
                    >
                  </td>
                  <td>{{ c.assessable }} / {{ c.total }}</td>
                  <td>{{ c.monthly }}</td>
                  <td>
                    <div class="ji-chips">
                      <RouterLink
                        v-for="s in c.top"
                        :key="s.name"
                        class="ji-pill neutral"
                        :to="linkSkill(s.name, c.label)"
                        >{{ s.name }} · {{ s.count }}</RouterLink
                      >
                      <small v-if="!c.top.length">暂无已核验专业技能</small>
                    </div>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </article>
        <div class="ji-row foot-note">
          <span>仅展示当前库中允许查看的记录。{{ scoped.total - scoped.assessable }} 个岗位缺少可核对技能。</span>
          <RouterLink class="ji-link" to="/quality">核对数据质量 <Glyph name="arrow" :size="15" /></RouterLink>
        </div>
      </div>
    </template>
  </section>
</template>
<style scoped src="./dashboard.css"></style>
