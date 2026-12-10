import { createRouter, createWebHistory } from 'vue-router'
import ResearchView from '../views/ResearchView.vue'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    { path: '/', name: 'search', component: ResearchView },
    { path: '/achievements/:id', name: 'detail', component: ResearchView },
    { path: '/scholars/:id', name: 'scholar', component: ResearchView },
    { path: '/overview', name: 'overview', component: ResearchView },
  ],
})

export default router
