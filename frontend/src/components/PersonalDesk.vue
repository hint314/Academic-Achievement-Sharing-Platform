<script setup lang="ts">
import ChangePassword from './ChangePassword.vue'
import { computed } from 'vue'
import { auth, roleNames, type PortalGrant } from '../auth'
import ReadingRoom from './ReadingRoom.vue'
defineProps<{ portals: PortalGrant[]; busy: boolean; error: string }>()
const user = computed(() => auth.session?.account)
</script>

<template>
  <section v-if="user" class="desk">
    <header>
      <div class="identity">
        <span class="initial">{{ user.login_name.slice(0,1).toUpperCase() }}</span>
        <div><h1>我的账号</h1><div class="byline">{{ user.login_name }}　<span>{{ roleNames[user.role] }}</span></div></div>
      </div>
      <RouterLink to="/">发现成果 →</RouterLink>
    </header>
    <div class="layout">
      <ReadingRoom/>
      <aside>
        <p v-if="busy">正在读取门户…</p>
        <p v-else-if="error" role="alert">{{ error }}</p>
        <section v-for="portal in portals" :key="portal.id" class="portal">
          <h2>{{ portal.name }}</h2>
          <RouterLink v-if="portal.public" :to="'/scholars/'+portal.scholar_id">我的学者主页 ↗</RouterLink>
          <span v-else>门户未公开</span>
          <RouterLink :to="'/account/portals/'+portal.id">编辑个人资料</RouterLink>
        </section>
        <h2>学者服务</h2>
        <RouterLink to="/?finder=1">查找学者 <span>→</span></RouterLink>
        <RouterLink to="/claims">我的认领申请 <span>→</span></RouterLink>
        <details>
          <summary>账号信息</summary>
          <p>账号状态　{{ user.active ? '正常' : '已停用' }}</p>
          <p>登录有效期至 {{ new Date(auth.session?.expires_at || '').toLocaleString('zh-CN') }}</p>
        </details>
        <ChangePassword/>
      </aside>
    </div>
  </section>
</template>

<style scoped>
header,.identity { display:flex; align-items:center; gap:22px; }
header { justify-content:space-between; padding:32px 4%; margin-bottom:42px; color:var(--paper); background:var(--muted) url('../assets/academy-fresco.png') center 46% / cover; background-blend-mode:multiply; }
.initial { display:grid; place-items:center; width:68px; aspect-ratio:1; border-radius:50%; border:1px solid var(--line); font:34px Georgia,serif; flex:none; }
h1,h2 { font-family:'Songti SC',serif; margin:0; }
h1 { font-size:32px; }
.byline { overflow-wrap:anywhere; }
.byline span { color:var(--line); }
header a { flex:none; border:1px solid var(--line); padding:8px 16px; }
.layout { display:grid; grid-template-columns:minmax(0,1fr) 25%; gap:6%; }
aside h2 { font-size:21px; padding-bottom:10px; border-bottom:1px solid var(--accent); }
aside a { display:flex; justify-content:space-between; padding:14px 0; border-bottom:1px solid var(--line); }
aside span,aside p { color:var(--muted); }
a:hover { text-decoration:underline; text-underline-offset:4px; }
.portal { margin-bottom:34px; overflow-wrap:anywhere; }
.portal a { color:var(--accent); }
summary { padding-top:18px; cursor:pointer; }
@media(max-width:760px){
 .layout { display:flex; flex-direction:column; gap:30px; }
 aside { display:contents; }
 .portal { order:-1; display:flex; align-items:center; flex-wrap:wrap; gap:6px 14px; margin:0; }
 .portal h2 { width:100%; }
 header { margin-bottom:24px; padding:20px; }
 header a { display:none; }
 .initial { width:50px; }
 h1 { font-size:24px; }
}
</style>
