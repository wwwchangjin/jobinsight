<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, apiError } from '../api'
import { setSession } from '../auth'
import { setToken } from '../tokenStorage'
import axios from 'axios'

const route = useRoute()
const router = useRouter()
const register = computed(() => route.name === 'register')
const email = ref('')
const displayName = ref('')
const password = ref('')
const confirm = ref('')
const error = ref('')
const busy = ref(false)

async function submit() {
  if (register.value && password.value !== confirm.value) {
    error.value = '两次输入的密码不一致。'
    return
  }
  busy.value = true
  error.value = ''
  try {
    const credentials = { email: email.value.trim(), password: password.value }
    if (register.value) await api.auth.register({ ...credentials, displayName: displayName.value.trim() })
    const session = await api.auth.login(credentials)
    if (!setToken(session.accessToken)) {
      error.value = '浏览器禁止了会话存储，无法保存登录状态。请允许站点存储后重试。'
      return
    }
    setSession(session.user)
    const dest = route.query.redirect
    await router.replace(typeof dest === 'string' && /^\/(?![\/\\])/.test(dest) && router.resolve(dest).matched.length
      ? dest : '/profile')
  } catch (e) {
    error.value = axios.isAxiosError(e) && e.response?.status === 409 ? '此邮箱已注册，请登录。' : apiError(e)
  } finally { busy.value = false }
}
</script>

<template>
  <section class="page workspace auth-page">
    <form class="panel block" @submit.prevent="submit">
      <span class="eyebrow">JOBINSIGHT</span>
      <h1>{{ register ? '创建账号' : '登录' }}</h1>
      <p>保存技能档案，查看评估记录和学习进度。</p>
      <label v-if="register">显示名称<input v-model.trim="displayName" required maxlength="100" autocomplete="nickname" /></label>
      <label>邮箱<input v-model="email" type="email" required maxlength="254" autocomplete="email" /></label>
      <label>密码<input v-model="password" type="password" minlength="8" maxlength="128" required
        :autocomplete="register ? 'new-password' : 'current-password'" placeholder="8 至 128 个字符" /></label>
      <label v-if="register">确认密码<input v-model="confirm" type="password" required autocomplete="new-password" /></label>
      <p v-if="error" role="alert">{{ error }}</p>
      <button class="primary-action" :disabled="busy">{{ busy ? '请稍候…' : register ? '注册并登录' : '登录' }}</button>
      <RouterLink class="text-link" :to="{ name: register ? 'login' : 'register', query: route.query }" @click="error = ''">
        {{ register ? '已有账号，去登录' : '注册新账号' }}
      </RouterLink>
    </form>
  </section>
</template>
