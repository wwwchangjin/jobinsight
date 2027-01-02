import { createApp } from 'vue'
import App from './App.vue'
import { router } from './router'
import './styles.css'
import './system.css'
import './campus.css'

import { browserMode } from './browserApi'

function start() {
  createApp(App).use(router).mount('#app')
}

if (browserMode) {
  import('./ClassroomGate.vue').then(({ default: Gate }) => {
    const gate = createApp(Gate, { onEnter() { gate.unmount(); start() } })
    gate.mount('#app')
  })
} else {
  start()
}
