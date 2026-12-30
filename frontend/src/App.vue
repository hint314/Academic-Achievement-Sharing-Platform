<script setup lang="ts">
import { computed, ref, watch, watchEffect } from 'vue'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import { personal, storageError, myPortals } from './library'
import { auth, signOut } from './auth'
import { searchQuery } from './research'
import './style.css'

const router = useRouter()
const route = useRoute()
const titles: Record<string, string> = {
  assistant: 'AI 学术助手', welcome: '首页', detail: '成果详情', reader: '全文阅读', scholar: '学者门户',
  'claim-create': '认领学者门户', graph: '学术关系图谱', overview: '数据概览',
  login: '登录', register: '注册', account: '我的账号', 'portal-access': '编辑门户',
  'admin-reviews': '去重与来源复核', 'admin-accounts': '账号管理',
  'my-claims': '我的认领', 'my-claim': '认领详情', 'admin-claims': '认领审核',
  'admin-claim': '审核认领申请', 'admin-collection-tasks': '采集任务管理', forbidden: '没有访问权限',
}
watchEffect(() => {
  const title = route.name === 'search' && route.query.finder === '1' ? '学者检索'
    : route.path === '/examples/cooperation' ? '合作分析示例' : titles[String(route.name)]
  document.title = title ? title + ' · 知源' : 'AASP · 学术成果分享平台'
})
const menuOpen = ref(false)
const toggle = ref<HTMLButtonElement>()
const content = ref<HTMLElement>()
function closeMenu() {
  if (!menuOpen.value) return
  menuOpen.value = false
  toggle.value?.focus()
}
function leaveHeader(event: FocusEvent) {
  if (!(event.currentTarget as HTMLElement).contains(event.relatedTarget as Node | null)) menuOpen.value = false
}
watch(() => route.fullPath, () => { menuOpen.value = false })
function skipNavigation() {
  content.value?.focus({ preventScroll: true })
  content.value?.scrollIntoView({ block: 'start' })
}
const signing = computed(() => route.name === 'login' || route.name === 'register')
const returnQuery = computed(() => route.name === 'detail' || route.name === 'scholar' || route.name === 'overview' || route.name === 'graph' || Object.keys(route.query).length
  ? { next:route.fullPath } : {})
const viewingRecord = computed(() => route.name === 'detail' || route.name === 'scholar')
const discovery = computed(() => viewingRecord.value ? { name: 'search', query: searchQuery(route.query) } : '/')
const collectionEnabled = router.hasRoute('admin-collection-tasks')
const leaving = ref(false), logoutError = ref('')
async function logout() {
  leaving.value = true
  logoutError.value = ''
  try { await signOut(); await router.push('/') }
  catch { logoutError.value = '退出失败，请重试' }
  finally { leaving.value = false }
}
</script>

<template>
  <a class="skip-nav" href="#content" @click.prevent="skipNavigation">跳至正文</a>
  <header class="site-header" @keydown.esc="closeMenu" @focusout="leaveHeader">
    <RouterLink to="/welcome" class="brand" aria-label="知源 · AASP 学术成果分享平台">
      <svg viewBox="0 0 40 40" width="38" height="38" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">
        <path d="M3 14 20 5l17 9H3ZM5 17h30M5 32h30M2 36h36M9 19v11m7-11v11m8-11v11m7-11v11"/>
      </svg>
      <span>知源</span>
    </RouterLink>
    <RouterLink v-if="signing" class="return-site" to="/">返回成果发现 →</RouterLink>
    <button v-else ref="toggle" class="nav-toggle" aria-controls="primary-nav" :aria-expanded="menuOpen"
      @click="menuOpen = !menuOpen">
      <svg aria-hidden="true" width="17" height="17" viewBox="0 0 18 18" stroke="currentColor" stroke-width="1.6">
        <path :d="menuOpen ? 'M3 3L15 15M15 3L3 15' : 'M1 3H17M1 9H17M1 15H17'"/>
      </svg>菜单
    </button>
    <nav v-if="!signing" id="primary-nav" aria-label="主导航" :class="{ open: menuOpen }"
      @click="menuOpen = false">
      <RouterLink to="/welcome">首页</RouterLink>
      <RouterLink :to="discovery" :class="{ current: viewingRecord }">成果发现</RouterLink>
      <RouterLink to="/assistant">AI 助手</RouterLink>
      <RouterLink to="/graph">关系图谱</RouterLink>
      <RouterLink to="/overview">数据概览</RouterLink>
      <RouterLink v-if="personal" to="/account">我的书房</RouterLink>
      <RouterLink v-if="myPortals?.length === 1 && myPortals[0]?.public" :to="'/scholars/' + myPortals[0].scholar_id">我的主页</RouterLink>
      <RouterLink v-else-if="personal" to="/claims">我的认领</RouterLink>
      <template v-if="auth.session?.account.role === 'ADMIN'">
        <RouterLink v-if="collectionEnabled" to="/admin/collection-tasks">采集任务</RouterLink>
        <RouterLink to="/admin/reviews">成果复核</RouterLink>
        <RouterLink to="/admin/accounts">账号管理</RouterLink>
        <RouterLink to="/admin/claims">认领审核</RouterLink>
      </template>
    </nav>
    <div v-if="auth.ready && !signing" class="account-nav">
      <template v-if="auth.session">
        <RouterLink to="/account" class="account-link">{{ auth.session.account.login_name }}</RouterLink>
        <button class="text-button" :disabled="leaving" @click="logout">{{ leaving ? '退出中…' : '退出登录' }}</button>
      </template>
      <template v-else><RouterLink :to="{name:'login',query:returnQuery}">登录</RouterLink><RouterLink :to="{name:'register',query:returnQuery}">注册</RouterLink></template>
      <span v-if="logoutError" class="inline-error" role="alert">{{ logoutError }}</span>
    </div>
  </header>
  <p v-if="storageError" class="error" role="alert">{{ storageError }}</p>
  <main id="content" ref="content" tabindex="-1" :class="{ entrance: signing || route.name === 'welcome' }"><RouterView /></main>
  <footer v-if="!signing && route.name !== 'welcome'">知源 · 学术成果分享平台 <span>Academic Achievement Sharing Platform</span></footer>
</template>
