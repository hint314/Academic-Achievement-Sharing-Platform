<script setup lang="ts">
import { vFieldError } from '../fieldError'
import ActionDialog from '../components/ActionDialog.vue'
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { ApiError, get, write } from '../api'
import { auth, clearIdentity, refreshIdentity } from '../auth'
import { actionNames, materialInput, validateLinks, statusNames, type ClaimDetail } from '../claims'

const route = useRoute(), router = useRouter()
const admin = computed(() => Boolean(route.meta.adminOnly))
const value = ref<ClaimDetail | null>(null), busy = ref(true), saving = ref(false), error = ref(''), notice = ref('')
const action = ref(''), reason = ref(''), internalNote = ref(''), note = ref(''), urls = ref('')
let commandKey = crypto.randomUUID(), materialKey = crypto.randomUUID(), sequence = 0
const active = computed(() => value.value && ['PENDING_VERIFICATION', 'PENDING_REVIEW'].includes(value.value.status))
const actions = computed(() => value.value?.status === 'PENDING_VERIFICATION' ? ['verify', 'reject_verification', 'request_materials'] : ['approve', 'reject', 'request_materials'])
async function fail(e: unknown) {
  if (e instanceof ApiError && e.status === 401) { clearIdentity(); await router.replace({ name: 'login', query: { next: route.fullPath } }) }
  else error.value = (e as Error).message
}
async function load() {
  const current = ++sequence
  busy.value = true; error.value = ''; action.value = ''
  materialKey = crypto.randomUUID()
  try {
    const result = await get<ClaimDetail>((admin.value ? '/admin' : '/me') + '/claims/' + route.params.id)
    if (current === sequence) value.value = result
    if (!admin.value && result.status === 'APPROVED') await refreshIdentity()
  } catch (e) { if (current === sequence) { value.value = null; await fail(e) } }
  finally { if (current === sequence) busy.value = false }
}
function cancelAction() {
  if (saving.value) return
  action.value = ''
  error.value = ''
}
function choose(name: string) {
  action.value = name; reason.value = ''; internalNote.value = ''; commandKey = crypto.randomUUID(); error.value = ''; notice.value = ''
}
async function execute() {
  if (!value.value) return
  saving.value = true; error.value = ''
  try {
    const body = { command_key: commandKey, expected_version: value.value.version }
    await write((admin.value ? '/admin' : '/me') + '/claims/' + value.value.id + (admin.value ? '/actions' : '/withdraw'),
      admin.value ? { ...body, action: action.value, reason: reason.value, internal_note: internalNote.value } : body, auth.session?.csrf_token)
    notice.value = '操作已完成'
    await load()
  } catch (e) { await fail(e) }
  finally { saving.value = false }
}
async function supplement() {
  if (!value.value) return
  saving.value = true; error.value = ''
  try {
    await write('/me/claims/' + value.value.id + '/materials', {
      command_key: materialKey, expected_version: value.value.version, ...materialInput(note.value, urls.value),
    }, auth.session?.csrf_token)
    note.value = ''; urls.value = ''; notice.value = '补充材料已提交，历史材料已保留'
    await load()
  } catch (e) { await fail(e) }
  finally { saving.value = false }
}
watch(() => route.fullPath, () => { value.value = null; notice.value = ''; load() }, { immediate: true })
</script>

<template>
  <RouterLink class="back" :to="admin ? '/admin/claims' : '/claims'">返回申请列表</RouterLink>
  <p v-if="error && !action" role="alert" class="form-error">{{ error }}</p>
  <p v-if="notice" role="status" class="form-success">{{ notice }}</p>
  <p v-if="busy" role="status" class="loading">正在读取申请…</p>
  <template v-else-if="value">
    <section class="hero"><div class="eyebrow">Claim details</div><h1>{{ value.scholar_name }} 的认领申请</h1><span class="role-badge" data-testid="claim-state">{{ statusNames[value.status] }}</span> <span v-if="value.supplement_requested" class="supplement-badge">待补充材料</span></section>
    <div class="claim-toolbar"><button class="secondary-button" :disabled="saving" @click="load">刷新申请</button><RouterLink v-if="value.status === 'APPROVED'" :to="'/account/portals/' + value.portal_id" class="source-link">维护获授权的门户</RouterLink></div>
    <section class="account-panel claim-section"><h2>申请资料</h2><dl class="account-details"><dt>申请姓名</dt><dd>{{ value.claimed_name }}</dd><dt>所属机构</dt><dd>{{ value.claimed_institution }}</dd><dt>联系邮箱</dt><dd>{{ value.contact || '历史资料未提供' }}</dd><template v-if="admin"><dt>申请账号</dt><dd>{{ value.applicant_login }}</dd></template></dl><p class="form-hint">联系方式和证明材料仅申请人、管理员可见。</p>
      <p v-if="value.supplement_reason" class="bio-text"><strong>{{ value.supplement_requested ? '补件要求：' : '最近补件要求：' }}</strong>{{ value.supplement_reason }}</p>
      <p v-if="value.decision_reason" class="bio-text"><strong>处理意见：</strong>{{ value.decision_reason }}</p>
    </section>
    <section class="account-panel claim-section"><h2>证明材料</h2><article v-for="material in value.materials" :key="material.version" class="material-version"><h3>材料版本 {{ material.version }}</h3><p class="form-hint">{{ new Date(material.created_at).toLocaleString('zh-CN') }}</p><p class="bio-text">{{ material.note }}</p><ul><li v-for="link in material.links" :key="link.url"><a :href="link.url" target="_blank" rel="noopener noreferrer" class="source-link">{{ link.label }}</a></li></ul></article><p v-if="!value.materials.length">暂无材料。</p></section>
    <section v-if="admin && value.review_history?.length" class="account-panel claim-section"><h2>内部审核记录</h2><article v-for="event in value.review_history" :key="event.version" class="material-version"><h3>{{ actionNames[event.action] }}</h3><p class="bio-text">{{ event.reason }}</p><p v-if="event.internal_note" class="bio-text">内部备注：{{ event.internal_note }}</p><p class="form-hint">{{ new Date(event.created_at).toLocaleString('zh-CN') }}</p></article></section>
    <section v-if="active" class="account-panel claim-section">
      <h2>{{ admin ? '处理申请' : '申请操作' }}</h2>
      <p v-if="admin">请核对身份、所属机构与成果关联后作出决定。</p>
      <div class="form-actions claim-actions">
        <template v-if="admin"><button v-for="name in actions" :key="name" class="secondary-button" :disabled="saving || (value.supplement_requested && ['verify', 'approve'].includes(name))" @click="choose(name)">{{ actionNames[name] }}</button></template>
        <button v-else class="secondary-button" :disabled="saving" @click="choose('withdraw')">撤回申请</button>
      </div>
      <ActionDialog v-if="action" :title="'确认' + actionNames[action]" :busy="saving" :error="error" @cancel="cancelAction">
        <form @submit.prevent="execute"><fieldset :disabled="saving">
        <template v-if="admin"><label for="decision-reason">{{ action === 'request_materials' ? '补件要求' : '处理意见' }}</label><textarea id="decision-reason" v-field-error v-model="reason" required minlength="2" maxlength="1000" rows="3"></textarea><label for="internal-note">内部备注（仅管理员可见）</label><textarea id="internal-note" v-model="internalNote" maxlength="2000" rows="2"></textarea></template>
        <p v-else>撤回后本次申请将结束。如需认领，可重新提交申请。</p>
        <div class="form-actions"><button class="primary" type="submit">{{ saving ? '正在处理…' : '确认' + actionNames[action] }}</button><button class="secondary-button" type="button" @click="cancelAction">取消</button></div>
        </fieldset></form>
      </ActionDialog>
    </section>
    <section v-if="active && !admin" class="account-panel claim-section"><h2>补充材料</h2><p>每次提交会保留为新版本，供管理员结合原材料核验。</p><form @submit.prevent="supplement"><fieldset :disabled="saving"><label for="supplement-note">补充说明</label><textarea id="supplement-note" v-field-error v-model="note" required minlength="10" maxlength="5000" rows="4"></textarea><label for="supplement-links">补充证明链接</label><textarea id="supplement-links" aria-describedby="supplement-hint" v-field-error="validateLinks" v-model="urls" required rows="3" placeholder="每行一个 HTTPS 链接"></textarea><p id="supplement-hint">填写 1–5 个 HTTPS 链接，每行一个，不含账号密码。补充说明需 10–5000 字。</p><button class="primary form-submit" type="submit">{{ saving ? '正在提交…' : '提交补充材料' }}</button></fieldset></form></section>
  </template>
</template>
