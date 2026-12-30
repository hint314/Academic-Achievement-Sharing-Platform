import { createRouter, createWebHistory } from 'vue-router'
import DiscoveryView from '../views/DiscoveryView.vue'
import { collectionTasksApi } from '../collectionTasks'
import { reviewsApi } from '../reviews'
import { auth, refreshIdentity } from '../auth'

const ResearchView = () => import('../views/ResearchView.vue')

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  scrollBehavior(to, from, saved) {
    if (saved) return saved
    if (to.name === 'scholar' && to.path === from.path) return false
    return { top: 0 }
  },
  routes: [
    { path: '/assistant', name: 'assistant', component: () => import('../views/AssistantView.vue'), meta: { requiresAuth: true } },
    { path: '/welcome', name: 'welcome', component: () => import('../views/WelcomeView.vue') },
    { path: '/', name: 'search', component: DiscoveryView },
    { path: '/achievements/:id', name: 'detail', component: ResearchView },
    { path: '/achievements/:id/read', name: 'reader', component: () => import('../views/PaperReader.vue') },
    { path: '/scholars/:id', name: 'scholar', component: ResearchView },
    { path: '/scholars/:id/claim', name: 'claim-create', component: () => import('../views/ClaimCreateView.vue'), meta: { requiresAuth: true } },
    { path: '/graph', name: 'graph', component: () => import('../views/GraphView.vue') },
    { path: '/examples/cooperation', component: () => import('../components/SampleRelations.vue') },
    { path: '/overview', name: 'overview', component: () => import('../views/OverviewView.vue') },
    { path: '/login', name: 'login', component: () => import('../views/AuthView.vue') },
    { path: '/register', name: 'register', component: () => import('../views/AuthView.vue') },
    { path: '/account', name: 'account', component: () => import('../views/AccountView.vue'), meta: { requiresAuth: true } },
    { path: '/account/portals/:id', name: 'portal-access', component: () => import('../views/PortalAccessView.vue'), meta: { requiresAuth: true } },
    {
      path: '/admin/reviews', name: 'admin-reviews',
      component: () => import('../views/ReviewQueueView.vue'),
      meta: { requiresAuth: true, adminOnly: true },
      props: { client: reviewsApi },
    },
    { path: '/admin/accounts', name: 'admin-accounts', component: () => import('../views/AdminAccountsView.vue'), meta: { requiresAuth: true, adminOnly: true } },
    { path: '/claims', name: 'my-claims', component: () => import('../views/ClaimListView.vue'), meta: { requiresAuth: true } },
    { path: '/claims/:id', name: 'my-claim', component: () => import('../views/ClaimDetailView.vue'), meta: { requiresAuth: true } },
    { path: '/admin/claims', name: 'admin-claims', component: () => import('../views/ClaimListView.vue'), meta: { requiresAuth: true, adminOnly: true } },
    { path: '/admin/claims/:id', name: 'admin-claim', component: () => import('../views/ClaimDetailView.vue'), meta: { requiresAuth: true, adminOnly: true } },
    { path: '/forbidden', name: 'forbidden', component: () => import('../views/ForbiddenView.vue') },
  ],
})

// 仅在后端已挂载采集模块的联调环境启用，默认构建保留现有入口。
if (import.meta.env.VITE_COLLECTION_TASKS === 'true') {
  router.addRoute({
    path: '/admin/collection-tasks', name: 'admin-collection-tasks',
    component: () => import('../views/CollectionTasksView.vue'),
    meta: { requiresAuth: true, adminOnly: true },
    props: { client: collectionTasksApi },
  })
}

router.beforeEach(async to => {
  // 公开检索与身份查询并行，进入其他页面时仍等待同一份身份结果。
  if (to.name === 'search' && !to.meta.requiresAuth && !to.meta.adminOnly) {
    if (!auth.ready) void refreshIdentity().catch(() => { /* 账号服务异常时仍允许公开检索。 */ })
    return
  }
  if (!auth.ready || to.meta.requiresAuth) {
    try { await refreshIdentity() } catch { /* Public browsing remains available if account service is down. */ }
  }
  if (to.meta.requiresAuth && !auth.session) return { name: 'login', query: { next: to.fullPath } }
  if (to.meta.adminOnly && auth.session?.account.role !== 'ADMIN') return { name: 'forbidden' }
})

export default router
