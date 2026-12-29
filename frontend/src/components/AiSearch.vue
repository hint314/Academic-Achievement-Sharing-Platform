<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { auth } from '../auth'
import { ApiError, typeNames, write } from '../api'
import { accessNames } from '../research'

interface Filters {
  q: string; institution: string; source: string; achievement_type: string | null
  year_from: number | null; year_to: number | null; open_access: string | null
  sort: 'newest' | 'oldest' | 'relevance'; notice: string
}
const route = useRoute(), router = useRouter()
const question = ref(''), error = ref(''), busy = ref(false)
const filters = ref<Filters>()
const tags = computed(() => {
  const f = filters.value
  if (!f) return []
  return [f.q, f.institution, f.source, typeNames[f.achievement_type || ''],
    accessNames[f.open_access || ''], f.year_from && (f.year_from === f.year_to ? f.year_from + ' 年' : f.year_from + '–' + f.year_to),
    { newest:'最新优先', oldest:'最早优先', relevance:'相关性优先' }[f.sort]].filter(Boolean)
})
watch(question, () => { filters.value = undefined; error.value = '' })

async function parse() {
  if (!auth.session || busy.value) return
  error.value = ''
  busy.value = true
  filters.value = undefined
  try {
    filters.value = await write<Filters>('/me/ai/search', {question: question.value.trim()}, auth.session.csrf_token)
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : '解析失败，请稍后重试或切换到普通检索'
  } finally { busy.value = false }
}
const emit = defineEmits<{ applied: [] }>()
function apply() {
  const f = filters.value
  if (!f) return
  const single = f.year_from === f.year_to
  router.push({ name:'search', query: {
    q:f.q || undefined, institution:f.institution || undefined, source:f.source || undefined,
    achievement_type:f.achievement_type || undefined, open_access:f.open_access || undefined,
    year:single && f.year_from ? f.year_from : undefined,
    year_from:single ? undefined : f.year_from, year_to:single ? undefined : f.year_to, sort:f.sort,
  } })
  emit('applied')
}
</script>

<template>
  <form class="ai-search" @submit.prevent="parse">
    <div v-if="auth.session" class="search-form">
      <input v-model="question" minlength="2" maxlength="200" required :disabled="busy" aria-label="AI 检索需求"
        placeholder="例如，近五年清华大学关于图神经网络的开放获取论文">
      <button class="primary" :disabled="busy || question.trim().length < 2">{{ busy ? '解析中…' : '解析条件' }}</button>
    </div>
    <RouterLink v-else :to="{name:'login', query:{next:route.fullPath}}">登录后使用 AI 搜索 →</RouterLink>
    <small>通义千问会处理这段描述。请勿输入隐私信息，结果来自本站公开成果。</small>
    <div v-if="filters" class="preview" aria-live="polite">
      <span v-for="(tag,i) in tags" :key="i">{{ tag }}</span>
      <button type="button" class="secondary-button" @click="apply">应用条件并检索</button>
    </div>
    <small v-if="filters?.notice">{{ filters.notice }}</small>
    <div v-if="error" role="alert">{{ error }}</div>
  </form>
</template>

<style scoped>
.ai-search { flex: 1; min-width: 0; }
small { display: block; color: var(--muted); margin-top: 8px; }
.preview { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 12px; }
.preview span { background: var(--paper); padding: 5px 10px; border: 1px solid var(--line); overflow-wrap: anywhere; }
</style>
