<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { cachedClass, unlockBrowser } from './browserApi'

import Glyph from './components/Glyph.vue'
const cards = [{icon:'chart',name:'市场洞察'}, {icon:'resume',name:'简历匹配'}, {icon:'spark',name:'AI 学习计划'}]
const emit = defineEmits<{ enter: [] }>()
const code = ref('')
const pending = ref(false)
const error = ref('')

onMounted(() => { if (cachedClass()) void unlock() })

async function unlock() {
  if (pending.value) return
  pending.value = true
  error.value = ''
  try {
    if (await unlockBrowser(code.value.trim())) emit('enter')
    else error.value = '访问码不正确或已更新，请重新输入。'
  } catch {
    error.value = '运行环境加载失败，请刷新重试，并允许浏览器使用会话存储。'
  } finally {
    pending.value = false
  }
}
</script>

<template>
  <div class="entry">
    <section class="welcome">
      <div class="welcome-copy"><b>JobInsight</b><h1>从岗位需求出发，<br>找到学习方向。</h1><p>浏览招聘样本，了解薪资与技能分布。<br>用一份简历，看看自己和目标岗位的距离。</p></div>
      <div class="mini-deck"><div v-for="(card,i) in cards" :key="card.name"><span>0{{i+1}}</span><Glyph :name="card.icon" :size="29"/><strong>{{card.name}}</strong></div></div>
    </section>
    <form @submit.prevent="unlock">
      <b class="access-label">课堂工作台</b>
      <h2>欢迎使用 JobInsight</h2>
      <p>请输入访问码，进入招聘数据分析系统。</p>
      <label>课堂访问码
        <input v-model="code" type="password" required maxlength="64" autocomplete="off" placeholder="请输入共享访问码" />
      </label>
      <div role="alert">{{ error }}</div>
      <button :disabled="pending">{{ pending ? '正在加载分析引擎…' : '进入课堂演示' }}</button>
      <small>首次加载约 20 MB。分析在浏览器内运行，简历不会上传。测试账号和计划仅保留在当前标签页。</small>
      <small>限课程交流。样本来自 BOSS 直聘岗位摘要与北京市公共数据开放平台历史数据。选用 AI 时请使用自己的密钥。</small>
    </form>
  </div>
</template>

<style scoped>
.entry{min-height:100dvh;display:grid;grid-template-columns:minmax(0,550px) minmax(0,450px);justify-content:center;align-content:center;background:#f4f1eb;padding:38px;line-height:1.7;color:#16243d}
.welcome,form{padding:clamp(28px,4vw,55px);display:flex;flex-direction:column;justify-content:center}
.welcome{background:#17243d;color:#fff;border-radius:28px 0 0 28px;gap:55px}
.welcome b{display:flex;align-items:center;gap:10px;letter-spacing:-.6px;font-size:21px}
.welcome b:before{content:"";display:inline-block;width:28px;height:28px;border-radius:9px;background:linear-gradient(#f38450 0 0) 6px 14px/3px 8px no-repeat,linear-gradient(#f38450 0 0) 13px 6px/3px 16px no-repeat,linear-gradient(#f38450 0 0) 20px 10px/3px 12px no-repeat,#ffffff20}
.welcome h1{font-size:clamp(30px,3.1vw,45px);line-height:1.36;margin:50px 0 20px;letter-spacing:-1px;color:white}
.welcome p{color:#d8e0ec;font-size:15px;line-height:1.9}
.mini-deck{display:grid;grid-template-columns:repeat(3,1fr);gap:13px}
.mini-deck div{display:flex;flex-direction:column;gap:6px;padding:17px 14px;background:#ffa47b;color:#17243d;border-radius:17px;font-size:14px}
.mini-deck div:nth-child(2){background:#f5ead9}
.mini-deck div:nth-child(3){background:#b4cfb6}
.mini-deck span{font-size:12px;margin-bottom:24px}
form{background:white;border-radius:0 28px 28px 0}
form h2{font-size:clamp(23px,2vw,29px);margin:17px 0 3px;color:#17243d}
.access-label{color:#b24a20;font-size:13px;letter-spacing:2px}
form p,small{color:#68758a;font-size:14px;margin:0 0 30px}
label{font-size:14px;font-weight:600}
button,input{display:block;width:100%;border-radius:12px;padding:14px 17px;font-size:15px}
input{margin:9px 0 18px;border:1px solid #dedcd7;background:#fcfaf6}
button{cursor:pointer;background:#17243d;color:white;border:none;font-weight:600}
button:hover{background:#355272}
button:disabled{opacity:.7}
small{display:block;margin:19px 0 0;font-size:12px;line-height:1.8}
[role=alert]{color:#a13220;font-size:14px}
@media(max-width:800px){.entry{padding:16px;grid-template-columns:minmax(0,500px)}.welcome{border-radius:23px 23px 0 0;padding:22px 26px;gap:18px}.welcome h1,.welcome p{display:none}.mini-deck{gap:8px}.mini-deck div{padding:12px 8px;font-size:12px;align-items:center}.mini-deck span{display:none}.mini-deck svg{width:22px;height:22px}form{padding:26px;border-radius:0 0 23px 23px}form h2{margin-top:6px}form p{margin-bottom:18px}}
</style>
