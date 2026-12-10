<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import { ApiError, get } from '../api'
import { auth, clearIdentity, roleNames, type PortalGrant } from '../auth'

const router = useRouter()
const portals = ref<PortalGrant[]>([]), busy = ref(true), error = ref('')
onMounted(async () => {
  try { portals.value = (await get<{ items: PortalGrant[] }>('/me/portals')).items }
  catch (e) {
    if (e instanceof ApiError && e.status === 401) { clearIdentity(); await router.replace({ name: 'login', query: { next: '/account' } }) }
    else error.value = (e as Error).message
  } finally { busy.value = false }
})
</script>

<template>
  <section v-if="auth.session">
    <div class="hero"><div class="eyebrow">My account</div><h1>我的账号</h1><p>管理登录身份，查看你的门户授权。</p></div>
    <div class="account-grid">
      <section class="account-panel">
        <h2>账号信息</h2>
        <dl class="account-details">
          <dt>用户名</dt><dd>{{ auth.session.account.login_name }}</dd>
          <dt>角色</dt><dd><span class="role-badge">{{ roleNames[auth.session.account.role] }}</span></dd>
          <dt>账号状态</dt><dd>正常</dd>
          <dt>登录有效期至</dt><dd>{{ new Date(auth.session.expires_at).toLocaleString('zh-CN', { hour12: false }) }}</dd>
        </dl>
        <div class="account-shortcuts"><RouterLink to="/claims" class="source-link">我的认领申请</RouterLink><template v-if="auth.session.account.role === 'ADMIN'"><RouterLink to="/admin/accounts" class="source-link">进入账号管理</RouterLink><RouterLink to="/admin/claims" class="source-link">进入认领审核</RouterLink></template></div>
      </section>
      <section class="account-panel">
        <h2>获准维护的门户</h2>
        <p v-if="busy" role="status">正在读取授权…</p>
        <p v-else-if="error" role="alert" class="form-error">{{ error }}</p>
        <template v-else-if="portals.length">
          <article v-for="portal in portals" :key="portal.id" class="grant-row"><h3>{{ portal.name }}</h3><span>{{ portal.public ? '公开门户' : '非公开门户' }}</span><RouterLink :to="'/account/portals/' + portal.id" class="source-link">查看门户授权</RouterLink></article>
        </template>
        <p v-else>暂无获准维护的学者门户。维护权限须在门户认领审核通过后获得。</p>
      </section>
    </div>
  </section>
</template>
