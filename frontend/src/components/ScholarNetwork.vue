<script setup lang="ts">
import { ref } from 'vue'
import { get, type Statistics } from '../api'
import { updated } from '../research'

const props = defineProps<{ id: string }>()
type Result = { scholar: string; generated_at: string; sample_size: number; synthetic_count: number; collaborators: number;
  edges: { name: string; id: string; count: number }[] }
const model = ref<Result>(), fields = ref<Statistics['by_field']>([])
const field = ref(''), institution = ref(''), busy = ref(false), error = ref('')
const filter = ref('')

async function load() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  const params = new URLSearchParams()
  if (field.value) params.set('field_id', field.value)
  if (institution.value.trim()) params.set('institution', institution.value.trim())
  const label = [fields.value.find(f => f.key === field.value)?.label, institution.value.trim()].filter(Boolean)
  try {
    model.value = await get('/scholars/' + props.id + '/network?' + params)
    filter.value = label.join(' · ') || '全部领域与机构'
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
      <select v-model="field" aria-label="合作领域">
        <option value="">全部领域</option>
        <option v-for="f in fields" :key="f.key" :value="f.key">{{ f.label }}</option>
      </select>
      <input v-model="institution" placeholder="成果署名机构" aria-label="合作机构" maxlength="255">
      <button class="primary" :disabled="busy">更新统计</button>
    </form>
    <p v-if="busy" role="status">正在统计…</p>
    <p v-else-if="error" role="alert">{{ error }}</p>
    <template v-else-if="model">
      <p>{{ filter }} · 全时段 · {{ model.sample_size }} 项公开成果 · {{ model.collaborators }} 位公开合作者</p>
      <p v-if="model.sample_size < 30">样本有限，合作次数仅供参考。</p>
      <p v-if="model.synthetic_count">其中 {{ model.synthetic_count }} 项为模拟数据，仅用于演示。</p>
      <p v-if="!model.edges.length">样本不足，当前没有共同成果达到 2 项的公开合作者。</p>
      <ul v-else>
        <li v-for="edge in model.edges" :key="edge.id">
          <span>{{ model.scholar }}</span>
          <span class="edge"><span>{{ edge.count }} 项</span>
            <i :style="{ height: Math.min(8, 1 + Math.log2(edge.count)) + 'px' }"></i></span>
          <RouterLink :to="{ name: 'scholar', params: { id: edge.id } }">{{ edge.name }}</RouterLink>
        </li>
      </ul>
      <small>同一成果只计一次，按共同成果数展示前 20 位，至少合作 2 次。更新于 {{ updated(model.generated_at) }}</small>
    </template>
  </details>
</template>

<style scoped>
.network { margin:20px 0; overflow-wrap:anywhere; }
summary { cursor:pointer; font-weight:600; }
form { display:flex; flex-wrap:wrap; gap:10px; margin:16px 0; }
select,input { min-width:0; width:min(100%,16rem); padding:8px; }
ul { padding:0; }
li { display:grid; grid-template-columns:1fr minmax(55px, 25%) 1fr; gap:12px; align-items:center; margin:12px 0; }
li > span:first-child { text-align:right; }
.edge { text-align:center; font-size:.87rem; }
i { display:block; background:currentColor; border-radius:4px; margin-top:3px; }
</style>
