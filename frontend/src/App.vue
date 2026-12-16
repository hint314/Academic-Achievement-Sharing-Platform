<script setup lang="ts">
import { ref } from 'vue'
import { RouterLink, RouterView, useRouter } from 'vue-router'
import { auth, signOut } from './auth'
import './style.css'

const router = useRouter()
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
    <RouterLink to="/" class="brand" aria-label="AASP 学术成果分享平台">
      <span>知源<small>AASP · ACADEMIC INDEX</small></span>
    </RouterLink>
    <nav aria-label="主导航">
      <RouterLink to="/" :class="{ current: ['detail', 'scholar'].includes(String($route.name)) }">成果发现</RouterLink>
      <RouterLink to="/overview">数据概览</RouterLink>
      <template v-if="auth.session?.account.role === 'ADMIN'">
        <RouterLink v-if="collectionEnabled" to="/admin/collection-tasks">采集任务</RouterLink>
        <RouterLink to="/admin/accounts">账号管理</RouterLink>
        <RouterLink to="/admin/claims">认领审核</RouterLink>
      </template>
    </nav>
    <div v-if="auth.ready" class="account-nav">
      <template v-if="auth.session">
        <RouterLink to="/account" class="account-link">{{ auth.session.account.login_name }}</RouterLink>
        <button class="text-button" :disabled="leaving" @click="logout">{{ leaving ? '退出中…' : '退出登录' }}</button>
      </template>
      <template v-else><RouterLink to="/login">登录</RouterLink><RouterLink to="/register">注册</RouterLink></template>
      <span v-if="logoutError" class="inline-error" role="alert">{{ logoutError }}</span>
    </div>
  </header>
  <main><RouterView /></main>
  <footer>Academic Achievement Sharing Platform <span>公开元数据 · 来源可追溯</span></footer>
</template>
