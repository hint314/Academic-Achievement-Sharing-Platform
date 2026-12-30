<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { get, type Statistics } from '../api'

const props = defineProps<{
  options: Statistics['by_field']
  selected: string[]
  expanded: boolean
  state: 'loading' | 'ready' | 'error'
}>()
const emit = defineEmits<{ change: [ids: string[]]; close: []; retry: [] }>()
const keyword = ref('')
const pageSize = 50
const limit = ref(pageSize)
const searchInput = ref<HTMLInputElement>()
const list = ref<HTMLElement>()
type Topic = { key:string; label:string }
const remote = ref<Topic[]>([])
const known = ref(new Map<string,string>())
const names = computed(() => new Map([...known.value, ...props.options.map(item => [item.key, item.label] as const)]))
const checking = ref(false)
const lookupFailed = ref(false)
// 统计表只有主领域，另查公开分类目录，补齐别名和只作为交叉学科出现的主题。
watch(keyword, (text, _, cleanup) => {
  remote.value = []
  lookupFailed.value = false
  const q = text.trim()
  checking.value = !!q
  if (!q) return
  let active = true
  const timer = window.setTimeout(async () => {
    try {
      const rows = await get<Topic[]>('/fields?q=' + encodeURIComponent(q))
      if (!active) return
      remote.value = rows
      rows.forEach(row => known.value.set(row.key,row.label))
    } catch {
      if (active) lookupFailed.value = true
    } finally {
      if (active) checking.value = false
    }
  }, 300)
  cleanup(() => { active = false; clearTimeout(timer) })
})
const domain = ref('')
const subject = ref(''), branch = ref('')
// 分类表只在展开面板或回显已选领域时加载，失败时按原始名称平铺。
const classify = shallowRef<typeof import('../subjects').subjectPath>()
const catalogFailed = ref(false)
watch(() => props.expanded || !!props.selected.length, async needed => {
  if (!needed || classify.value) return
  try {
    classify.value = (await import('../subjects')).subjectPath
    catalogFailed.value = false
  } catch {
    catalogFailed.value = true
  }
}, { immediate: true })
const catalogPending = computed(() => !classify.value && !catalogFailed.value)
const classified = computed(() => catalogPending.value ? [] : props.options.map(item => {
  const [group, discipline, direction] = classify.value?.(item.label) ?? ['其他学科', '未分类', '其他主题']
  return { ...item, group, discipline, direction }
}))
const domains = computed(() => [...new Set(classified.value.map(row => row.group))])
const grouped = computed(() => domains.value.some(name => name !== '其他学科'))
const subjects = computed(() => [...new Set(classified.value.filter(row => row.group === domain.value).map(row => row.discipline))])
const branches = computed(() => [...new Set(classified.value.filter(row =>
  row.group === domain.value && row.discipline === subject.value).map(row => row.direction))])
const matches = computed(() => {
  const term = keyword.value.trim().toLowerCase()
  if (term) {
    const local = classified.value.filter(row =>
    [row.label, row.direction, row.discipline, row.group].some(name => name?.toLowerCase().includes(term)))
    const ids = new Set(local.map(row => row.key))
    return [...local, ...remote.value.filter(row => !ids.has(row.key))]
  }
  if (!grouped.value) return classified.value
  return classified.value.filter(row => row.group === domain.value && row.discipline === subject.value && (!branch.value || row.direction === branch.value))
})
const showSelected = ref(false)
const branchIds = computed(() => new Set(matches.value.map(item => item.key)))
const complete = computed(() => matches.value.length > 0 && matches.value.every(item => props.selected.includes(item.key)))
function toggleBranch() {
  const remaining = props.selected.filter(id => !branchIds.value.has(id))
  emit('change', complete.value ? remaining : [...remaining, ...branchIds.value])
  showSelected.value = false
}

function chooseDomain(name: string) {
  domain.value = name
  subject.value = ''
  keyword.value = ''
}
watch(subject, () => { branch.value = '' })
watch([domain, subject, branch], () => {
  limit.value = pageSize
  if (list.value) list.value.scrollTop = 0
})

watch(() => props.expanded, () => {
  showSelected.value = false
  keyword.value = ''
  limit.value = pageSize
  if (props.expanded) searchInput.value?.focus()
}, { flush: 'post' })
watch(keyword, () => {
  limit.value = pageSize
  if (list.value) list.value.scrollTop = 0
})

function toggle(id: string) {
  emit('change', props.selected.includes(id)
    ? props.selected.filter(key => key !== id)
    : [...props.selected, id])
}

function handleKey(event: KeyboardEvent) {
  // 中文输入法在选词时也会使用方向键、回车和 Esc。
  if (event.isComposing || event.keyCode === 229) return
  if (event.key === 'Escape') {
    emit('close')
    return
  }
  if (event.target !== searchInput.value) return
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    list.value?.querySelector('input')?.focus()
    return
  }
  if (event.key !== 'Enter') return
  event.preventDefault()
  const first = matches.value[0]
  if (first) toggle(first.key)
}
</script>

<template>
  <section v-show="expanded || selected.length" class="picker" aria-label="领域筛选" @keydown="handleKey">
    <div v-if="selected.length" class="chosen" aria-label="已选领域" role="group">
      <button v-if="selected.length > 3" type="button" class="text-button" @click="showSelected = !showSelected">
        {{ showSelected ? '收起已选' : '查看已选 ' + selected.length + ' 项' }}
      </button>
      <button v-for="id in selected.length > 3 && !showSelected ? [] : selected" :key="id" type="button" @click="toggle(id)">
        {{ names.get(id) || '领域' }}{{ !grouped || !names.has(id) ? ' #' + id : '' }} ×
      </button>
      <button type="button" class="text-button" @click="emit('change', [])">清空领域</button>
    </div>
    <template v-if="expanded">
      <div class="tools">
        <input ref="searchInput" v-model="keyword" type="search" maxlength="100" aria-label="搜索领域" placeholder="学科、主题或编码">
        <button type="button" class="text-button" @click="emit('close')">收起</button>
      </div>
      <div v-if="grouped && !keyword.trim() && state === 'ready'" class="branches">
        <button v-if="domain" type="button" class="up" @click="subject ? subject = '' : chooseDomain('')">
          ‹ {{ subject || domain }}
        </button>
        <template v-if="!domain">
          <button v-for="group in domains" :key="group" type="button" @click="chooseDomain(group)">{{ group }} <span>›</span></button>
        </template>
        <template v-else-if="!subject">
          <button v-for="name in subjects" :key="name" type="button" @click="subject = name">{{ name }} <span>›</span></button>
        </template>
        <select v-else v-model="branch" aria-label="细分方向">
          <option value="">全部方向</option>
          <option v-for="name in branches" :key="name" :value="name">{{ name }}</option>
        </select>
        <button v-if="branch && matches.length" type="button" class="batch" @click="toggleBranch">
          {{ complete ? '取消全选' : '全选此方向' }}（{{ matches.length }}）
        </button>
      </div>
      <p v-if="state === 'loading' || (state === 'ready' && catalogPending)" role="status">正在加载领域…</p>
      <p v-else-if="state === 'error'" role="status">
        领域列表加载失败，已选条件仍然有效。
        <button type="button" class="text-button" @click="emit('retry')">重试加载领域</button>
      </p>
      <p v-else-if="checking && !matches.length" role="status">正在查找领域…</p>
      <p v-else-if="lookupFailed && !matches.length" role="status">目录暂时不可用，请重新输入。</p>
      <p v-else-if="keyword.trim() && !matches.length" role="status">暂无匹配领域</p>
      <p v-if="catalogFailed && state === 'ready'" role="status">分类暂不可用，仍可按领域名称查找。</p>
      <div ref="list" class="choices">
        <label v-for="item in matches.slice(0, limit)" :key="item.key">
          <input type="checkbox" :checked="selected.includes(item.key)" @change="toggle(item.key)">
          <span>{{ item.label }} <small v-if="!grouped">#{{ item.key }}</small></span>
        </label>
        <button v-if="matches.length > limit" type="button" class="text-button" @click="limit += pageSize">
          查看更多（已显示 {{ limit }} 项）
        </button>
      </div>
    </template>
  </section>
</template>

<style scoped>
.branches select { width:100%; margin:8px 0; }
.branches button { width:100%; background:none; border:none; border-bottom:1px solid var(--line); display:flex; justify-content:space-between; padding:10px 4px; text-align:left; color:inherit; }
.branches button:hover, .branches .up { color:var(--accent); font-weight:bold; }
.picker { margin: 0; font-size: 14px; }
.chosen, .tools { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.chosen + .tools { margin-top: 12px; }
.chosen button:not(.text-button) { background: transparent; color: var(--accent); border: 1px solid var(--line); padding: 6px; text-align:left; max-width:100%; border-radius: 0; overflow-wrap: anywhere; }
.tools input { flex: 1; min-width: 0; border: 1px solid #c9c1ae; padding: 10px; font-size: 16px; }
.choices { max-height: min(36vh, 320px); overflow: auto; display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 260px), 1fr)); }
.choices label { display: flex; align-items: center; gap: 8px; padding: 8px; min-height: 44px; cursor: pointer; overflow-wrap: anywhere; }
.choices label:hover, .choices label:focus-within { background: #f0eddf; }
.choices input { flex: none; width: 17px; height: 17px; accent-color: var(--ink); }
.choices small, p { color: #686553; }
.choices button { grid-column: 1 / -1; min-height: 44px; }
</style>
