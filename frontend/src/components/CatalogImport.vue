<script setup lang="ts">
import { computed, ref, watch } from 'vue'
interface Result { external_id: string; status: keyof typeof labels; achievement_id?: string; review_id?: string }
const labels = { published: '已发布', review_required: '待复核', linked: '已关联来源', unchanged: '无变化' }
const props = defineProps<{
  sources: { id:string; name:string; url:string; mapping?:Record<string,string> }[]
  selected?: { id:string; name:string }
  submit: (body:unknown) => Promise<Result[]>
}>()
const source = ref(''), payload = ref(''), results = ref<Result[]>([])
const busy = ref(false), error = ref('')
watch(() => props.sources, list => {
  if (!list.some(item => item.id === source.value)) source.value = ''
})
watch([source, payload, () => props.selected?.id], () => { results.value = []; error.value = '' })
const preview = computed(() => {
  try {
    const raw = JSON.parse(payload.value)
    if (!Array.isArray(raw) || raw.length < 1 || raw.length > 100) throw Error('请提供 1 至 100 条记录的 JSON 数组')
    const rules = props.sources.find(item => item.id === source.value)?.mapping ?? {}
    const records = raw.map(row => {
      if (!row || typeof row !== 'object' || Array.isArray(row)) throw new Error('每条记录必须是对象')
      const entries = Object.entries(row).map(([key, value]) => [Object.hasOwn(rules, key) ? rules[key] : key, value])
      if (new Set(entries.map(pair => pair[0])).size !== entries.length) throw new Error('映射后字段重复，请核对输入')
      return Object.fromEntries(entries)
    })
    return { records, error: '' }
  } catch (cause) {
    return { records: [], error: cause instanceof SyntaxError ? 'JSON 格式有误，请检查引号、逗号和括号。' : cause instanceof Error ? cause.message : '无法预览记录' }
  }
})
async function importRecords() {
  if (busy.value || !props.selected || !source.value || preview.value.error) return
  busy.value = true
  error.value = ''
  results.value = []
  try {
    results.value = await props.submit({ source_id:source.value, field_id:props.selected.id, records:preview.value.records })
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '导入失败，请核对记录后重试。'
  } finally { busy.value = false }
}
</script>

<template>
  <fieldset :disabled="busy">
    <p>{{ selected ? '主领域为 ' + selected.name : '请先在“领域分类与别名”中选择主领域' }}。每批限同一已核准站点的 1～100 条记录。</p>
    <form @submit.prevent="importRecords">
      <label>登记来源<select v-model="source" required>
        <option disabled value="">选择来源</option>
        <option v-for="s in sources" :key="s.id" :value="s.id">{{ s.name }} · {{ s.url }}</option>
      </select></label>
      <label class="wide">公开元数据 JSON<textarea v-model="payload" required rows="5" placeholder="格式见 docs/examples/catalog.json，按来源分批粘贴"></textarea></label>
      <p v-if="payload && preview.error" role="alert">{{ preview.error }}</p>
      <p v-else-if="preview.records.length">共 {{ preview.records.length }} 条 · 首条题名 {{ preview.records[0]?.title || '未提供' }}</p>
      <button class="primary" :disabled="!selected || !source || !!preview.error">导入并检查重复</button>
    </form>
    <p v-for="r in results" :key="r.external_id">{{ r.external_id }} · {{ labels[r.status] }}
      <span v-if="r.review_id">复核编号 #{{ r.review_id }}{{ r.status === 'review_required' ? '，请切换至复核队列并刷新' : '' }}</span>
      <RouterLink v-if="r.achievement_id && r.status !== 'review_required'" :to="'/achievements/' + r.achievement_id">查看成果</RouterLink>
    </p>
    <p v-if="error" role="alert">{{ error }}</p>
    <p aria-live="polite">{{ busy ? '正在处理…' : results.length ? '已处理 ' + results.length + ' 条记录' : '' }}</p>
  </fieldset>
</template>

<style scoped>
fieldset { padding:0; border:0; min-width:0; }
form,label { display:grid; gap:10px; min-width:0; }
select,textarea { width:100%; padding:10px; font:inherit; }
button { justify-self:start; min-height:44px; }
[role=alert] { color:var(--error); }
</style>
