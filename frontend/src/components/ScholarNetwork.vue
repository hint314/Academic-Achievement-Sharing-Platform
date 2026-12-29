<script setup lang="ts">
import { computed, ref } from 'vue'
import { get, type Statistics } from '../api'

const props = defineProps<{ id: string }>()
type Result = { synthetic_count: number; edges: { name: string; id: string; count: number }[] }
const model = ref<Result>(), fields = ref<Statistics['by_field']>([])
const field = ref(''), institution = ref(''), busy = ref(false), error = ref('')
const matches = computed(() => fields.value.filter(f =>
  f.label.toLowerCase().includes(field.value.trim().toLowerCase())).slice(0, 30))

async function load() {
  if (busy.value) return
  const topic = matches.value.find(f => f.label === field.value.trim())
  if (field.value.trim() && !topic) {
    error.value = '请从列表中选择研究主题'
    return
  }
  busy.value = true
  error.value = ''
  const params = new URLSearchParams()
  if (topic) params.set('field_id', topic.key)
  if (institution.value.trim()) params.set('institution', institution.value.trim())
  try {
    model.value = await get('/scholars/' + props.id + '/network?' + params)
  } catch { error.value = '合作统计暂不可用，请重试。' }
  finally { busy.value = false }
}
async function open(event: Event) {
  if (!(event.target as HTMLDetailsElement).open || model.value || busy.value) return
  void load()
  try { fields.value = (await get<Statistics>('/statistics')).by_field }
  catch { fields.value = [] }
}
</script>

<template>
  <details class="network" @toggle="open">
    <summary>查看学者合作网络</summary>
    <form @submit.prevent="load">
      <input v-model="field" type="search" list="network-fields" aria-label="合作领域" placeholder="搜索研究主题">
      <datalist id="network-fields">
        <option v-for="f in matches" :key="f.key" :value="f.label"></option>
      </datalist>
      <input v-model="institution" placeholder="署名机构" aria-label="合作机构" maxlength="255">
      <button class="primary" :disabled="busy">筛选</button>
    </form>
    <p v-if="busy" role="status">正在查询…</p>
    <p v-else-if="error" role="alert">{{ error }}</p>
    <template v-else-if="model">
      <p v-if="model.synthetic_count">含 {{ model.synthetic_count }} 项模拟数据</p>
      <p v-if="!model.edges.length">暂无共同成果达到 2 项的合作者。</p>
      <ul v-else>
        <li v-for="edge in model.edges" :key="edge.id">
          <RouterLink :to="{ name: 'scholar', params: { id: edge.id } }">{{ edge.name }}</RouterLink>
          <span>共同成果 {{ edge.count }} 项</span>
        </li>
      </ul>
    </template>
  </details>
</template>

<style scoped>
.network { margin:20px 0; overflow-wrap:anywhere; }
summary { cursor:pointer; font-weight:600; }
form { display:flex; flex-wrap:wrap; gap:10px; margin:16px 0; }
input { min-width:0; width:min(100%,16rem); padding:8px; background:transparent; border:1px solid var(--line); }
.primary { background:var(--ink); border:0; border-radius:0; }
ul { padding:0; max-width:640px; }
li { display:flex; justify-content:space-between; gap:12px; padding:12px 0; border-bottom:1px solid var(--line); }
li span { flex:none; }
li a { color:var(--accent); text-decoration:underline; text-underline-offset:4px; }
</style>
