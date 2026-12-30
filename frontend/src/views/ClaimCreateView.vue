<script setup lang="ts">
import { vFieldError } from '../fieldError'
import { onMounted, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { ApiError, get, write, type PublicScholar } from '../api'
import { auth, clearIdentity } from '../auth'
import { materialInput, validateLinks } from '../claims'

const route = useRoute(), router = useRouter()
const person = ref<PublicScholar | null>(null), busy = ref(true), saving = ref(false), error = ref('')
const claimedName = ref(''), institution = ref(''), contact = ref(''), note = ref(''), urls = ref('')
const requestKey = crypto.randomUUID()
onMounted(async () => {
  try { person.value = await get<PublicScholar>('/scholars/' + route.params.id); claimedName.value = person.value.name }
  catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
})
async function submit() {
  saving.value = true; error.value = ''
  try {
    const value = await write<{ id: string }>('/me/claims', {
      scholar_id: String(route.params.id), request_key: requestKey,
      claimed_name: claimedName.value, claimed_institution: institution.value, contact: contact.value,
      ...materialInput(note.value, urls.value),
    }, auth.session?.csrf_token)
    await router.replace('/claims/' + value.id)
  } catch (e) {
    if (e instanceof ApiError && e.status === 401) { clearIdentity(); await router.replace({ name: 'login', query: { next: route.fullPath } }) }
    else error.value = (e as Error).message
  } finally { saving.value = false }
}
</script>

<template>
  <RouterLink class="back" :to="'/scholars/' + route.params.id">返回学者门户</RouterLink>
  <p v-if="busy" class="loading" role="status">正在读取学者信息…</p>
  <p v-if="error" class="form-error" role="alert">{{ error }}</p>
  <section v-if="person" class="claim-form-page account-panel">
    <div class="eyebrow">Portal claim</div><h1>认领 {{ person.name }} 的门户</h1>
    <p v-if="person.claimed">此门户已被认领，不能重复申请。</p>
    <template v-else>
      <p>请提供可核验的身份与成果关联依据。联系方式和证明材料仅你与管理员可见。</p>
      <form @submit.prevent="submit"><fieldset :disabled="saving">
        <label for="claimed-name">申请姓名</label><input id="claimed-name" v-field-error v-model="claimedName" required minlength="2" maxlength="100" autocomplete="name">
        <label for="claimed-institution">所属机构</label><input id="claimed-institution" v-field-error v-model="institution" required minlength="2" maxlength="255" autocomplete="organization">
        <label for="claim-contact">联系邮箱</label><input id="claim-contact" v-field-error v-model="contact" type="email" required maxlength="254" autocomplete="email">
        <label for="claim-note">认领说明</label><textarea id="claim-note" v-field-error aria-describedby="note-length" v-model="note" required minlength="10" maxlength="5000" rows="5" placeholder="说明你与此学者记录、机构及成果的关联"></textarea>
        <p id="note-length" class="form-hint">至少 10 个字符，已填写 {{ note.length }} / 5000。</p>
        <label for="claim-links">证明链接</label><textarea id="claim-links" v-field-error="validateLinks" v-model="urls" required rows="3" aria-describedby="links-hint" placeholder="https://…"></textarea>
        <p id="links-hint" class="form-hint">填写 1–5 个 HTTPS 链接，每行一个，例如机构人员页、公开个人主页或可核验的成果页面。</p>
        <button type="submit" class="primary">{{ saving ? '正在提交…' : '提交认领申请' }}</button>
      </fieldset></form>
    </template>
  </section>
</template>
