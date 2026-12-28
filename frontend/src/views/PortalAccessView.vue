<script setup lang="ts">
import PortalRequests from '../components/PortalRequests.vue'
import { ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { ApiError, get, write } from '../api'
import { auth, clearIdentity } from '../auth'
import type { EditablePortal } from '../claims'

const route = useRoute(), router = useRouter()
const value = ref<EditablePortal | null>(null)
const error = ref(''), busy = ref(true), saving = ref(false), notice = ref('')
const bio = ref(''), interests = ref(''), homepage = ref(''), publicPortal = ref(true)
async function load() {
  value.value = null; error.value = ''; busy.value = true
  try {
    value.value = await get<EditablePortal>('/me/portals/' + route.params.id)
    bio.value = value.value.public_bio || ''; interests.value = value.value.research_interests.join('、')
    homepage.value = value.value.homepage_url || ''; publicPortal.value = value.value.public
  }
  catch (e) {
    if (e instanceof ApiError && e.status === 401) { clearIdentity(); await router.replace({ name: 'login', query: { next: route.fullPath } }) }
    else error.value = (e as Error).message
  } finally { busy.value = false }
}
async function save() {
  if (!value.value) return
  saving.value = true; error.value = ''; notice.value = ''
  try {
    value.value = await write<EditablePortal>('/me/portals/' + value.value.id, {
      expected_version: value.value.version, public_bio: bio.value, public: publicPortal.value,
      research_interests: interests.value.split(/[、,，\n]/).map(value => value.trim()).filter(Boolean),
      homepage_url: homepage.value.trim() || null,
    }, auth.session?.csrf_token, 'PATCH')
    notice.value = '门户信息已保存'
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) { clearIdentity(); await router.replace({ name: 'login', query: { next: route.fullPath } }) }
    else error.value = (e as Error).message
  } finally { saving.value = false }
}
watch(() => route.params.id, load, { immediate: true })
</script>

<template>
  <RouterLink class="back" to="/account">返回我的账号</RouterLink>
  <p v-if="notice" class="form-success" role="status">{{ notice }}</p>
  <div v-if="error"><p class="error" role="alert">{{ error }}</p><button class="secondary-button" :disabled="saving" @click="load">重新加载</button></div>
  <p v-if="busy" class="loading" role="status">正在核对门户授权…</p>
  <section v-else-if="value" class="account-panel">
    <div class="eyebrow">Portal access</div><h1>{{ value.name }}</h1>
    <p>你已获得此门户的维护权限。</p>
    <h2>编辑门户信息</h2>
    <form @submit.prevent="save"><fieldset :disabled="saving">
      <label for="portal-bio">公开简介</label><textarea id="portal-bio" v-model="bio" maxlength="5000" rows="6"></textarea>
      <label for="portal-interests">研究兴趣</label><input id="portal-interests" v-model="interests" aria-describedby="interests-hint"><p id="interests-hint" class="form-hint">最多 20 项，每项不超过 100 字，以逗号或顿号分隔。</p>
      <label for="portal-homepage">个人主页</label><input id="portal-homepage" v-model="homepage" type="url" maxlength="2083" placeholder="https://…"><p class="form-hint">可留空；填写时须使用 HTTPS 链接。</p>
      <label class="checkbox-label"><input v-model="publicPortal" type="checkbox">公开展示此门户</label>
      <button class="primary form-submit" type="submit">{{ saving ? '正在保存…' : '保存门户信息' }}</button>
    </fieldset></form>
    <RouterLink v-if="value.public" :to="'/scholars/' + value.scholar_id" class="source-link">查看公开门户</RouterLink>
  </section>
  <PortalRequests v-if="value && auth.session?.account.role === 'SCHOLAR'" :key="value.id" :portal="value.id" />
</template>
