<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { get, type Achievement } from '../api'

const props = defineProps<{ label: string; field?: boolean; multiple?: boolean; exclude?: string; disabled?: boolean }>()
const model = defineModel<string>()
type Choice = { id: string; title: string }
const text = ref(''), hint = ref(''), pending = ref(false), search = ref<HTMLInputElement>()
const options = ref<Choice[]>([]), names = ref<Record<string,string>>({})
const ids = computed(() => (model.value || '').split(/[、,， ]+/).filter(Boolean))
let sequence = 0
function clear() {
  sequence++
  options.value = []
  pending.value = false
  hint.value = ''
}
watch(text, clear, { flush: 'sync' })
watch(() => props.exclude, () => { text.value = ''; clear() })
async function lookup() {
  const q = text.value.trim()
  if (!q || pending.value) return
  clear()
  const run = sequence
  pending.value = true
  try {
    const term = encodeURIComponent(q)
    const rows = props.field
      ? (await get<{id:string; name:string; code:string}[]>('/admin/catalog/fields?q=' + term))
        .map(f => ({id:f.id,title:f.name + ' · ' + f.code}))
      : (await get<{items:Achievement[]}>('/achievements?page_size=10&q=' + term)).items
        .map(a => ({id:a.id,title:a.title + (a.year ? ' · ' + a.year : '')}))
    if (sequence !== run) return
    options.value = rows.filter(row => row.id !== props.exclude)
    hint.value = options.value.length ? '请选择匹配项，结果过多时请补充关键词。' : '未找到可选项，请更换关键词。'
  } catch {
    if (sequence === run) hint.value = '查询失败，请重试。'
  } finally {
    if (sequence === run) pending.value = false
  }
}
function pick(item: Choice) {
  if (props.disabled || item.id === props.exclude) return
  names.value[item.id] = item.title
  model.value = props.multiple ? [...new Set([...ids.value,item.id])].join('、') : item.id
  text.value = ''
  clear()
  nextTick(() => search.value?.focus())
}
</script>
<template>
  <div class="picker" @keydown.esc.stop="clear">
    <div class="lookup">
      <input type="search" ref="search" v-model="text" :aria-label="label" :disabled="disabled"
        :maxlength="field ? 100 : 200" :placeholder="field ? '名称、编码或别名' : '输入成果题名或关键词'"
        @keydown.enter.prevent="!$event.isComposing && lookup()">
      <button type="button" class="secondary-button" :disabled="disabled || pending || !text.trim()" @click="lookup">{{ label }}</button>
    </div>
    <div aria-live="polite">{{ pending ? '正在查找…' : hint }}</div>
    <div v-if="options.length" class="matches">
      <button v-for="o in options" type="button" :key="o.id" :disabled="disabled || (multiple && (ids.includes(o.id) || ids.length >= 20))"
        @click="pick(o)">{{ o.title }} · #{{ o.id }}</button>
    </div>
    <small v-if="multiple" :class="{ limit: ids.length >= 20 }">已选 {{ ids.length }} / 20，移除全部后保存可清空辅助领域。</small>
    <div v-if="ids.length" class="chosen" aria-live="polite">
      <button v-for="id in new Set(ids)" type="button" :key="id" :disabled="disabled"
        @click="model = ids.filter(x => x !== id).join('、')">
        <span class="sr-only">移除选择 </span>{{ names[id] }} #{{ id }} <span aria-hidden="true">×</span>
      </button>
    </div>
  </div>
</template>
<style scoped>
.picker { min-width:0; width:100%; max-width:44rem; font-size:14px; overflow-wrap:anywhere; }
.lookup { display:flex; gap:8px; flex-wrap:wrap; }
.lookup input { min-width:0; flex:1 1 12rem; font:inherit; font-size:16px; padding:8px; }
button, input { max-width:100%; min-height:44px; }
small { color:var(--muted); display:block; margin-top:6px; }
.limit { font-weight:700; }
.matches { display:grid; max-height:16rem; overflow:auto; border:1px solid var(--line); }
.matches button, .chosen button { text-align:left; padding:8px 12px; color:inherit; border:0; background:var(--surface); overflow-wrap:anywhere; }
.matches button + button { border-top:1px solid var(--line); }
.matches button:hover { color:var(--accent); text-decoration:underline; }
.chosen button { color:var(--accent); border:1px solid var(--line); border-radius:4px; margin-top:6px; }
.chosen { display:flex; gap:6px; flex-wrap:wrap; }
</style>
