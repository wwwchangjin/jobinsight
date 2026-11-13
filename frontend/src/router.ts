import { createRouter, createWebHistory } from 'vue-router'
import DashboardView from './views/DashboardView.vue'
import CareerAdviceView from './views/CareerAdviceView.vue'
import JobDetailView from './views/JobDetailView.vue'
import JobsView from './views/JobsView.vue'

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'dashboard', component: DashboardView },
    { path: '/jobs', name: 'jobs', component: JobsView },
    { path: '/jobs/:jobId', name: 'job-detail', component: JobDetailView },
    { path: '/career-advice', name: 'career-advice', component: CareerAdviceView },
  ],
  scrollBehavior: () => ({ top: 0 }),
})
