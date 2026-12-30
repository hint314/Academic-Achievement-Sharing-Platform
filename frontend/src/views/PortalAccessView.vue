<script setup lang="ts">
import { vFieldError } from '../fieldError'
import { loadPortals } from '../library'
import ProfileFields from '../components/ProfileFields.vue'
import PortalRequests from '../components/PortalRequests.vue'
import { ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { ApiError, get, write } from '../api'
import { auth, clearIdentity } from '../auth'
import type { EditablePortal } from '../claims'

const route = useRoute(), router = useRouter()
const value = ref<EditablePortal | null>(null)
const processing = ref(false)
const localPreview = location.hostname === '127.0.0.1' && !!document.querySelector('meta[name="personal-preview"]')
const error = ref(''), busy = ref(true), saving = ref(false), notice = ref('')
const bio = ref(''), interests = ref(''), homepage = ref(''), publicPortal = ref(true)
async function load() {
  value.value = null; notice.value = ''; error.value = ''; busy.value = true
  try {
    const loaded = await get<EditablePortal>('/me/portals/' + route.params.id)
    if (loaded.id !== String(route.params.id)) return
    value.value = loaded
    bio.value = value.value.public_bio || ''; interests.value = value.value.research_interests.join('、')
    homepage.value = value.value.homepage_url || ''; publicPortal.value = value.value.public
  }
  catch (e) {
    if (e instanceof ApiError && e.status === 401) { clearIdentity(); await router.replace({ name: 'login', query: { next: route.fullPath } }) }
    else error.value = (e as Error).message
  } finally { busy.value = false }
}
function checkInterests(text:string) {
  const topics = text.split(/[、,，\n]/).map(x => x.trim()).filter(Boolean)
  return topics.length > 20 || topics.some(x => x.length > 100) ? '最多 20 项，每项不超过 100 个字符。' : ''
}
async function save() {
  if (!value.value || processing.value || saving.value) return
  saving.value = true; error.value = ''; notice.value = ''
  try {
    value.value = await write<EditablePortal>('/me/portals/' + value.value.id, {
      ...(localPreview && value.value.profile ? {profile:value.value.profile} : {}),
      expected_version: value.value.version, public_bio: bio.value, public: publicPortal.value,
      research_interests: interests.value.split(/[、,，\n]/).map(value => value.trim()).filter(Boolean),
      homepage_url: homepage.value.trim() || null,
    }, auth.session?.csrf_token, 'PATCH')
    void loadPortals()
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

  <div v-if="error"><p class="error" role="alert">{{ error }}</p><button class="secondary-button" :disabled="saving" @click="load">重新加载</button></div>
  <p v-if="busy" class="loading" role="status">正在核对门户授权…</p>
  <section v-else-if="value" class="editor">
    <header><h1>{{ value.name }}</h1>
      <RouterLink v-if="value.public" :to="'/scholars/' + value.scholar_id">查看公开门户</RouterLink>
    </header>
    <h2>编辑门户信息</h2>
    <form @submit.prevent="save" @input="notice = ''"><fieldset :disabled="saving">
      <ProfileFields v-if="localPreview && value.profile" v-model="value.profile" @processing="processing = $event"/>
      <label for="portal-bio">公开简介</label><textarea id="portal-bio" v-model="bio" maxlength="5000" rows="6"></textarea>
      <label for="portal-interests">研究兴趣</label><input id="portal-interests" v-field-error="checkInterests" v-model="interests" placeholder="用逗号分隔，最多 20 项">
      <label for="portal-homepage">个人主页</label><input id="portal-homepage" v-field-error="text => text && !/^https:\/\//i.test(text) ? '请填写 HTTPS 网址。' : ''" v-model="homepage" type="url" maxlength="2083" placeholder="https://…（选填）">
      <label class="checkbox-label"><input v-model="publicPortal" type="checkbox">公开展示此门户</label>
      <div class="commit">
      <button :disabled="processing" class="primary form-submit" type="submit">{{ saving ? '正在保存…' : '保存门户信息' }}</button>
      <span v-if="notice" role="status">{{ notice }}</span>
      </div>
    </fieldset></form>

  </section>
  <PortalRequests v-if="value && auth.session?.account.role === 'SCHOLAR'" :key="value.id" :portal="value.id" />
</template>

<style scoped>
.editor { max-width:850px; margin:auto; }
header,.commit { display:flex; align-items:center; flex-wrap:wrap; gap:18px; }
header { justify-content:space-between; border-bottom:1px solid var(--accent); padding-bottom:14px; }
h1,h2 { font-family:'Songti SC',serif; }
h1 { font-size:34px; margin:0; overflow-wrap:anywhere; }
h2 { font-size:21px; }
a,.commit span { color:var(--accent); }
.editor :deep(input:not([type=checkbox])), textarea { border:1px solid var(--line); border-radius:0; background:transparent; padding:10px; }
.commit { margin:24px 0; }
.commit button { width:auto; background:var(--ink); border:0; border-radius:0; margin:0; }
</style>
