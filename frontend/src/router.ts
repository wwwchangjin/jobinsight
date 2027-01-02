import { createRouter, createWebHistory, createWebHashHistory } from 'vue-router'
import { authState, loadSession } from './auth'

export const router = createRouter({
  history: import.meta.env.VITE_BROWSER_CLASSROOM === '1' ? createWebHashHistory(import.meta.env.BASE_URL) : createWebHistory(),
  routes: [
    { path: '/lab', name: 'lab', component: () => import('./views/LabView.vue') },
    { path: '/quality', name: 'quality', component: () => import('./views/QualityView.vue') },
    { path: '/skills', name: 'skills', component: () => import('./views/SkillsView.vue') },
    { path: '/ask', name: 'ask', component: () => import('./views/AskView.vue') },
    { path: '/resume', name: 'resume', component: () => import('./views/ResumeView.vue') },
    { path: '/', name: 'dashboard', component: () => import('./views/DashboardView.vue') },
    { path: '/jobs', name: 'jobs', component: () => import('./views/JobsView.vue') },
    { path: '/jobs/:jobId', name: 'job-detail', component: () => import('./views/JobDetailView.vue') },
    { path: '/career-advice', name: 'career-advice', component: () => import('./views/CareerAdviceView.vue') },
    {
      path: '/career-plans',
      name: 'plans',
      component: () => import('./views/PlansView.vue'),
      meta: { requiresAuth: true },
    },
    {
      path: '/assessments',
      name: 'assessments',
      component: () => import('./views/AssessmentView.vue'),
      meta: { requiresAuth: true },
    },
    { path: '/login', name: 'login', component: () => import('./views/AuthView.vue') },
    { path: '/register', name: 'register', component: () => import('./views/AuthView.vue') },
    {
      path: '/profile',
      name: 'profile',
      component: () => import('./views/ProfileView.vue'),
      meta: { requiresAuth: true },
    },
  ],
  scrollBehavior: () => ({ top: 0 }),
})

router.beforeEach(async (to) => {
  await loadSession()
  if (to.meta.requiresAuth && !authState.user) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }
  if ((to.name === 'login' || to.name === 'register') && authState.user) {
    return { name: 'profile' }
  }
  return true
})
