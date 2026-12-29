<script setup lang="ts">
import { computed, ref } from 'vue'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import { personal, storageError, myPortals } from './library'
import { auth, signOut } from './auth'
import { searchQuery } from './research'
import './style.css'

const router = useRouter()
const route = useRoute()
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
  <header class="site-header">
    <RouterLink to="/welcome" class="brand" aria-label="AASP 学术成果分享平台">
      <svg viewBox="0 0 40 40" width="38" height="38" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true">
        <path d="M3 14 20 5l17 9H3ZM5 17h30M5 32h30M2 36h36M9 19v11m7-11v11m8-11v11m7-11v11"/>
      </svg>
      <span>知源</span>
    </RouterLink>
    <RouterLink v-if="signing" class="return-site" to="/">返回成果发现 →</RouterLink>
    <nav v-else aria-label="主导航">
      <RouterLink to="/welcome">首页</RouterLink>
      <RouterLink :to="discovery" :class="{ current: viewingRecord }">成果发现</RouterLink>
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
  <main :class="{ entrance: signing || route.name === 'welcome' }"><RouterView /></main>
  <footer v-if="!signing && route.name !== 'welcome'">知源 · 学术成果分享平台 <span>Academic Achievement Sharing Platform</span></footer>
</template>
