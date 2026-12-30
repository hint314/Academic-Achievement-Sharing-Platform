<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { ApiError, get } from '../api'
import { clearIdentity } from '../auth'
import { statusNames, type ClaimSummary } from '../claims'

const route = useRoute(), router = useRouter()
const admin = computed(() => Boolean(route.meta.adminOnly))
const status = ref(''), page = ref(1), total = ref(0), items = ref<ClaimSummary[]>([])
const draft = ref(''), keyword = ref('')
function search(clear = false) {
  if (busy.value) return
  if (clear) draft.value = status.value = ''
  keyword.value = draft.value.trim()
  page.value = 1
  void load()
}
const busy = ref(true), error = ref('')
let sequence = 0
async function load() {
  const current = ++sequence
  busy.value = true; error.value = ''
  try {
    const params = new URLSearchParams({ page: String(page.value), page_size: '20' })
    if (admin.value && keyword.value) params.set('q', keyword.value)
    if (status.value) params.set('status', status.value)
    const result = await get<{ items: ClaimSummary[]; total: number }>((admin.value ? '/admin' : '/me') + '/claims?' + params)
    if (current === sequence) { items.value = result.items; total.value = result.total }
  } catch (e) {
    if (current !== sequence) return
    items.value = []; total.value = 0
    if (e instanceof ApiError && e.status === 401) { clearIdentity(); await router.replace({ name: 'login', query: { next: route.fullPath } }) }
    else if (e instanceof ApiError && e.status === 403) await router.replace('/forbidden')
    else error.value = e instanceof TypeError ? '网络连接中断，请检查连接后重试。' : (e as Error).message
  } finally { if (current === sequence) busy.value = false }
}
watch(() => route.name, () => {
  draft.value = keyword.value = status.value = ''
  items.value = []
  page.value = 1
  void load()
}, { immediate: true })
</script>

<template>
  <section :class="{ 'claim-review': admin }">
    <div class="hero"><div class="eyebrow">Portal claims</div><h1>{{ admin ? '认领审核' : '我的认领申请' }}</h1><p>{{ admin ? '核验申请依据，处理补件与审核，并在通过后建立门户授权。' : '查看申请进展，补充证明材料或撤回未结束的申请。' }}</p></div>
    <form :role="admin ? 'search' : undefined" :aria-label="admin ? '认领检索' : undefined" :class="admin ? 'admin-search' : 'claim-toolbar'" @submit.prevent="search()">
      <input v-if="admin" v-model="draft" type="search" aria-label="检索认领申请" maxlength="100" placeholder="账号、学者姓名或机构" :disabled="busy">
      <label :class="{ 'sr-only': admin }" for="claim-status">申请状态</label>
      <select id="claim-status" v-model="status" :disabled="busy" @change="search()"><option value="">全部状态</option><option v-for="(name, key) in statusNames" :key="key" :value="key">{{ name }}</option></select>
      <button v-if="admin" class="primary" :disabled="busy">查询</button>
      <button v-if="admin" type="button" class="text-button" :disabled="busy" @click="search(true)">重置</button>
      <button type="button" class="secondary-button" :disabled="busy" @click="load">刷新列表</button>
    </form>
    <p v-if="error" role="alert" class="form-error">{{ error }}</p>
    <p v-else-if="busy" role="status" class="loading">正在读取申请…</p>
    <template v-else>
      <article v-for="item in items" :key="item.id" class="result-card claim-list-item">
        <div><span class="role-badge">{{ statusNames[item.status] }}</span> <span v-if="item.supplement_requested" class="supplement-badge">待补充材料</span><h2>{{ item.scholar_name }}</h2>
          <p v-if="admin && item.applicant_login" class="applicant">{{ item.applicant_login }}<template v-if="item.claimed_institution"> · {{ item.claimed_institution }}</template></p>
          <p class="form-hint">提交于 {{ new Date(item.created_at).toLocaleString('zh-CN') }}</p></div>
        <RouterLink :to="(admin ? '/admin/claims/' : '/claims/') + item.id" class="source-link">查看申请</RouterLink>
      </article>
      <p v-if="!items.length" class="empty">暂无符合条件的认领申请。{{ admin ? '请调整查询条件。' : '可从学者门户发起认领。' }}</p>
    </template>
    <div class="pagination"><button :disabled="page === 1 || busy" @click="page--; load()">上一页</button><span aria-live="polite">第 {{ page }} 页 · 共 {{ total }} 份</span><button :disabled="page * 20 >= total || busy" @click="page++; load()">下一页</button></div>
  </section>
</template>
<style scoped>
.claim-review .hero { padding:0 0 14px; }
.claim-review .hero h1 { margin:0 0 4px; }
.claim-review .eyebrow { display:none; }
@media (max-width:760px) {
  .claim-review .hero p { font-size:14px; line-height:1.5; margin:0; }
  .claim-review .admin-search { padding:10px 0; margin-bottom:12px; grid-template-columns:minmax(0,1fr) auto auto; }
  .admin-search input { grid-column:1/3; }
  .admin-search .primary { grid-area:1/3; padding:8px 14px; }
  .claim-review .admin-search .secondary-button { grid-column:3; padding:8px; }
}
</style>
