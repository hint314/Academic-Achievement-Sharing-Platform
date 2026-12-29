<script setup lang="ts">
import ChangePassword from '../components/ChangePassword.vue'
import PersonalDesk from '../components/PersonalDesk.vue'
import { personal } from '../library'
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
  <PersonalDesk v-if="personal" :portals="portals" :busy="busy" :error="error"/>
  <section v-else-if="auth.session">
    <h1>我的账号</h1>
    <div class="account-grid">
      <section class="account-panel">
        <h2>账号信息</h2>
        <dl class="account-details">
          <dt>用户名</dt><dd>{{ auth.session.account.login_name }}</dd>
          <dt>角色</dt><dd><span class="role-badge">{{ roleNames[auth.session.account.role] }}</span></dd>
          <dt>账号状态</dt><dd>{{ auth.session.account.active ? '正常' : '已停用' }}</dd>
          <dt>登录有效期至</dt><dd>{{ new Date(auth.session.expires_at).toLocaleString('zh-CN', { hour12: false }) }}</dd>
        </dl>
        <ChangePassword/>
      </section>
      <section class="account-panel">
        <h2>常用功能</h2>
        <nav class="actions">
          <RouterLink to="/claims">我的认领申请</RouterLink>
          <template v-if="auth.session.account.role === 'ADMIN'">
            <RouterLink to="/admin/reviews">成果复核</RouterLink>
            <RouterLink to="/admin/accounts">进入账号管理</RouterLink>
            <RouterLink to="/admin/claims">进入认领审核</RouterLink>
          </template>
          <RouterLink v-else :to="{name:'search',query:{finder:'1'}}">查找学者并申请认领</RouterLink>
        </nav>
        <h2 v-if="portals.length">获准维护的门户</h2>
        <p v-if="busy" role="status">正在读取授权…</p>
        <p v-else-if="error" role="alert" class="form-error">{{ error }}</p>
        <template v-else-if="portals.length">
          <article v-for="portal in portals" :key="portal.id" class="grant-row"><h3>{{ portal.name }}</h3><span>{{ portal.public ? '公开门户' : '非公开门户' }}</span><RouterLink :to="'/account/portals/' + portal.id" class="source-link">查看门户授权</RouterLink></article>
        </template>

      </section>
    </div>
  </section>
</template>

<style scoped>
h1, h2 { font-family:'Songti SC',SimSun,serif; }
h1 { font-size:34px; }
.account-panel { background:none; border:0; border-top:1px solid var(--accent); border-radius:0; padding:20px 0; }
.actions { display:grid; margin-bottom:24px; }
.actions a { display:flex; justify-content:space-between; padding:12px 0; border-bottom:1px solid var(--line); }
.actions a::after { content:'→'; }
.actions a:hover, .source-link { color:var(--accent); }
.role-badge { background:none; color:inherit; padding:0; }
.account-details dt { color:var(--muted); }
</style>
