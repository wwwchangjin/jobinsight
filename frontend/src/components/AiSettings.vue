<script setup lang="ts">
import { ref, watch } from 'vue'
import { configured, configureAI, keyDialog, remaining } from '../aiSession'
import Glyph from './Glyph.vue'

const modal = ref<HTMLDialogElement>()
const draft = ref('')
const error = ref('')
watch(keyDialog, (show) => {
  if (show) modal.value?.showModal()
  else modal.value?.close()
})
function close() {
  keyDialog.value = false
  draft.value = error.value = ''
}
function save() {
  const value = draft.value.trim()
  if (!/^sk-[a-zA-Z0-9_-]{16,160}$/.test(value)) {
    error.value = '请填写以 sk- 开头的完整密钥。'
    return
  }
  configureAI(value)
  close()
}
</script>
<template>
  <button class="ai-entry" @click="keyDialog=true"><Glyph name="spark" :size="16"/>{{ configured ? 'AI 已设置' : 'AI 设置' }}</button>
  <dialog class="ai-settings" ref="modal" aria-labelledby="key-heading" @close="close">
    <form @submit.prevent="save">
      <div class="ji-row"><b>DEEPSEEK</b><button type="button" class="ji-link" aria-label="关闭" @click="close"><Glyph name="close"/></button></div>
      <h2 id="key-heading">使用自己的 API Key</h2>
      <p>岗位问答、就业建议、学习计划和采集 Agent 可选用 DeepSeek。普通浏览、统计和简历匹配免费。</p>
      <label>{{ configured ? '更换密钥' : '个人密钥' }}
        <input class="ji-field" type="password" v-model="draft" placeholder="sk-…" maxlength="163" autocomplete="off" spellcheck="false"/>
      </label>
      <p class="ji-error" v-if="error" role="alert">{{error}}</p>
      <p>密钥只暂存在本页内存里，刷新或退出即清除。调用时经项目的 Cloudflare Worker 转发给 DeepSeek，代理不保存密钥。按你的账户用量收费。</p>
      <section>每个密钥每分钟 6 次，每天 60 次。每个 IP 每分钟 18 次，每天 180 次。全站每天 500 次，每月 5,000 次。按北京时间重置，模型请求失败也占次数。
        <strong v-if="remaining">上次调用后，当日密钥余量 {{ remaining.keyDay }} 次</strong>
      </section>
      <div class="ji-row">
        <a class="ji-link" href="https://platform.deepseek.com/api_keys" target="_blank" rel="noopener noreferrer">获取密钥 ↗</a>
        <button type="button" class="ji-link" v-if="configured" @click="configureAI();close()">清除</button>
        <button class="ji-btn primary" type="submit">本页使用</button>
      </div>
    </form>
  </dialog>
</template>
<style scoped>
.ai-entry { display:inline-flex; align-items:center; gap:6px; font-size:13px; font-weight:650; border:0; color:#864427; background:#ffe6d6; border-radius:24px; padding:9px 14px; white-space:nowrap; cursor:pointer }
.ai-settings{ padding:clamp(20px,4vw,34px); border:0; border-radius:24px; width:min(460px,92vw); max-height:90dvh; overflow:auto; color:var(--ink); margin:auto; box-shadow:0 20px 80px #14113030}
.ai-settings::backdrop{background:#1e1b4266;backdrop-filter:blur(5px)}
.ai-settings h2 {font-size:23px;margin:15px 0}
.ai-settings b {letter-spacing:2px;font-size:12px;color:#a44523}
.ai-settings p,.ai-settings section {font-size:13px;line-height:1.75;color:#596779;margin:14px 0 20px}
.ai-settings .ji-error {color:#9f2821}
.ai-settings label{font-weight:600;font-size:14px}
.ai-settings input{width:100%;margin-top:7px}
.ai-settings section{padding:15px;background:#f5f2eb;border-radius:12px}
.ai-settings strong{display:block;margin-top:8px}
@media(max-width:550px){.ai-entry{padding:7px 9px;font-size:12px}}
</style>
