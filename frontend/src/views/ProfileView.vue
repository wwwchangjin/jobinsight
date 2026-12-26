<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { api, apiError } from '../api'
import { authState, setSession } from '../auth'
import type { ProfileOptions, UserProfilePayload, UserExperience, UserExperiencePayload } from '../types'
import { parseProfileSkills } from '../assessmentModel.js'
import SearchableTagSelect from '../components/SearchableTagSelect.vue'

const name = ref('')
const phone = ref('')
const gender = ref('')
const skills = ref('')
const profile = ref<UserProfilePayload>()
const options = ref<ProfileOptions>()
const records = ref<UserExperience[]>([])
const editing = ref('')
const form = ref<UserExperiencePayload>()
const busy = ref(false)
const error = ref('')
const notice = ref('')
const labels = { CERTIFICATE: '证书', INTERNSHIP: '实习', PROJECT: '项目' }

async function run(action: () => Promise<void>) {
  error.value = notice.value = ''
  busy.value = true
  try { await action() } catch (e) { error.value = apiError(e) }
  finally { busy.value = false }
}

onMounted(() => run(async () => {
  const [me, prefs, tags, learned, entries] = await Promise.all([
    api.me(), api.userProfile(), api.profileOptions(), api.profile(), api.experiences(),
  ])
  setSession(me)
  name.value = me.displayName
  gender.value = me.gender ?? ''
  const { updatedAt, ...values } = prefs
  profile.value = values
  skills.value = learned.skills.join('，')
  options.value = tags
  records.value = entries
}))

async function personal(remove = false) {
  setSession(await api.updateMe({ displayName: name.value, gender: gender.value, phone: remove ? '' : phone.value.trim() || null }))
  phone.value = ''
  notice.value = '账号资料已更新。'
}

async function save() {
  if (!profile.value) return
  const data = { ...profile.value, educationMajor: profile.value.educationMajor?.trim() || null }
  await api.saveUserProfile(data)
  notice.value = '职业偏好已保存。'
}

async function saveSkills() {
  const saved = await api.saveProfile(parseProfileSkills(skills.value))
  skills.value = saved.skills.join('，')
  notice.value = '技能已保存。'
}

function edit(item?: UserExperience) {
  editing.value = item?.id || ''
  if (item) {
    const { id, createdAt, updatedAt, ...data } = item
    form.value = data
  } else form.value = { type: 'PROJECT', title: '', organization: null, roleTitle: null, industry: null,
    startDate: null, endDate: null, current: false, description: null }
}

async function saveRecord() {
  if (!form.value) return
  const data = { ...form.value, startDate: form.value.startDate || null, endDate: form.value.current ? null : form.value.endDate || null }
  if (editing.value) await api.updateExperience(editing.value, data)
  else await api.createExperience(data)
  form.value = undefined
  records.value = await api.experiences()
  notice.value = '经历已保存。'
}

async function remove(id: string) {
  if (!window.confirm('确定删除这条记录吗？')) return
  await api.deleteExperience(id)
  if (editing.value === id) form.value = undefined
  records.value = records.value.filter(item => item.id !== id)
  notice.value = '记录已删除。'
}

async function refresh() {
  const result = await api.refreshEmbeddings()
  notice.value = '已使用 ' + result.model + ' 更新 ' + result.stored + ' 条档案向量。'
}
</script>

<template>
  <section class="page workspace">
    <div class="page-heading"><div><span class="eyebrow">CAREER PROFILE</span><h1>个人档案</h1>
      <p>技能用于岗位评估，职业偏好和经历用于制定学习计划。</p></div></div>
    <div class="feedback" v-if="error || notice" :role="error ? 'alert' : 'status'">{{ error || notice }}</div>
    <p v-if="!profile && busy">正在读取档案…</p>
    <template v-if="profile && options">
      <div class="workspace-grid">
        <form class="panel block" @submit.prevent="run(() => personal())">
          <h2>账号资料</h2><p>{{ authState.user?.email }}</p>
          <label>显示名称<input required v-model.trim="name" maxlength="100" /></label>
          <label>性别<select v-model="gender"><option value="">未填写</option><option value="MALE">男</option>
            <option value="FEMALE">女</option><option value="OTHER">其他</option><option value="PREFER_NOT_TO_SAY">不透露</option></select></label>
          <label>电话<input type="tel" v-model="phone" maxlength="24" :placeholder="authState.user?.phoneMasked || '选填'" /></label>
          <button class="primary-action" :disabled="busy">保存资料</button>
          <button v-if="authState.user?.phoneMasked" type="button" class="text-link" :disabled="busy" @click="run(() => personal(true))">删除电话</button>
        </form>
        <form class="panel block" @submit.prevent="run(saveSkills)">
          <h2>技能档案</h2><p>专业技能和软技能都可以录入。用逗号、分号或换行分隔。</p>
          <textarea v-model="skills" rows="8" maxlength="20000" aria-label="技能" placeholder="Excel，SQL，项目管理"></textarea>
          <button class="primary-action" :disabled="busy">保存技能</button>
          <RouterLink class="text-link" to="/assessments">去评估 →</RouterLink>
        </form>
      </div>
      <form class="panel block" @submit.prevent="run(save)">
        <h2>教育和职业偏好</h2>
        <div class="workspace-grid">
          <div>
            <label>学历<select v-model="profile.educationLevel"><option :value="null">未填写</option>
              <option v-for="o in options.educationLevels" :key="o.value" :value="o.value">{{ o.label }}</option></select></label>
            <label>专业<input v-model="profile.educationMajor" maxlength="100" list="majors" /></label>
            <datalist id="majors"><option v-for="s in options.majors" :key="s" :value="s" /></datalist>
            <label>经验<select v-model="profile.experienceBand"><option :value="null">未填写</option>
              <option v-for="o in options.experienceBands" :key="o.value" :value="o.value">{{ o.label }}</option></select></label>
            <label>期望月薪<select v-model="profile.salaryBand"><option :value="null">未填写</option>
              <option v-for="o in options.salaryBands" :key="o.value" :value="o.value">{{ o.label }}</option></select></label>
          </div>
          <div>
            <p>意向城市</p><SearchableTagSelect v-model="profile.preferredCities" :options="options.cities" :hot="options.cities.slice(0,3)" />
            <p>目标岗位</p><SearchableTagSelect v-model="profile.targetRoles" :options="options.roles" />
            <p>偏好行业</p><SearchableTagSelect v-model="profile.preferredIndustries" :options="options.industries" />
          </div>
        </div>
        <button class="primary-action" :disabled="busy">保存偏好</button>
      </form>
      <article class="panel block">
        <h2>证书、实习和项目</h2>
        <div v-for="item in records" :key="item.id" class="history-line">
          <strong>{{ labels[item.type] }} · {{ item.title }}</strong> {{ item.organization }} {{ item.roleTitle }}
          <button class="text-link" :disabled="busy" @click="edit(item)">编辑</button>
          <button class="text-link" :disabled="busy" @click="run(() => remove(item.id))">删除</button>
          <p>{{ item.startDate }} {{ item.current ? '至今' : item.endDate }} {{ item.description }}</p>
        </div>
        <button v-if="!form" class="primary-action" @click="edit()">添加经历</button>
        <form v-else @submit.prevent="run(saveRecord)">
          <div class="workspace-grid">
            <label>类型<select v-model="form.type"><option v-for="(label, key) in labels" :key="key" :value="key">{{ label }}</option></select></label>
            <label>名称<input v-model.trim="form.title" maxlength="200" required /></label>
            <label>机构<input v-model="form.organization" maxlength="200" /></label>
            <label>角色<input v-model="form.roleTitle" maxlength="160" /></label>
            <label>行业<input v-model="form.industry" maxlength="100" /></label>
            <label>开始或颁发日期<input v-model="form.startDate" type="date" /></label>
            <label>结束日期<input v-model="form.endDate" type="date" :disabled="form.current" :min="form.startDate || undefined" /></label>
            <label><span><input type="checkbox" v-model="form.current" /> 至今</span></label>
          </div>
          <label>经历说明<textarea v-model="form.description" rows="4" maxlength="5000"></textarea></label>
          <button class="primary-action" :disabled="busy">保存经历</button>
          <button class="text-link" type="button" @click="form = undefined">取消</button>
        </form>
      </article>
      <article class="panel block">
        <h2>档案向量（可选）</h2>
        <p>更新会向千问发送已保存的技能、偏好和最近 30 条经历摘要，可能产生费用。请先移除经历中的敏感信息。</p>
        <button class="primary-action" :disabled="busy" @click="run(refresh)">更新档案向量</button>
      </article>
    </template>
  </section>
</template>
