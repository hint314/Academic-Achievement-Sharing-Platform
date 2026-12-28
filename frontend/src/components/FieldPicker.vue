<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { Statistics } from '../api'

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
const names = computed(() => new Map(props.options.map(item => [item.key, item.label])))
const matches = computed(() => {
  const term = keyword.value.trim().toLowerCase()
  return term ? props.options.filter(item => item.label.toLowerCase().includes(term)) : props.options
})

watch(() => props.expanded, () => {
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
      <button v-for="id in selected" :key="id" type="button" @click="toggle(id)">
        {{ names.get(id) || '领域' }} #{{ id }} ×
      </button>
      <button type="button" class="text-button" @click="emit('change', [])">清空领域</button>
    </div>
    <template v-if="expanded">
      <div class="tools">
        <input ref="searchInput" v-model="keyword" type="search" aria-label="搜索领域" placeholder="输入领域名称，回车切换首项">
        <button type="button" class="text-button" @click="emit('close')">收起</button>
      </div>
      <p v-if="state === 'loading'" role="status">正在加载领域…</p>
      <p v-else-if="state === 'error'" role="status">
        领域列表加载失败，已选条件仍然有效。
        <button type="button" class="text-button" @click="emit('retry')">重试加载领域</button>
      </p>
      <p v-else role="status">{{ matches.length ? '匹配 ' + matches.length + ' 个领域，可多选' : '暂无匹配领域' }}</p>
      <div ref="list" class="choices">
        <label v-for="item in matches.slice(0, limit)" :key="item.key">
          <input type="checkbox" :checked="selected.includes(item.key)" @change="toggle(item.key)">
          <span>{{ item.label }} <small>#{{ item.key }}</small></span>
        </label>
        <button v-if="matches.length > limit" type="button" class="text-button" @click="limit += pageSize">
          查看更多（已显示 {{ limit }} 项）
        </button>
      </div>
    </template>
  </section>
</template>

<style scoped>
.picker { margin: -12px 0 20px; padding: 14px; background: #fffcf5; border: 1px solid #d9d1be; font-size: 14px; }
.chosen, .tools { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.chosen + .tools { margin-top: 12px; }
.chosen button:not(.text-button) { background: #e6efe6; color: #245e52; border: 0; padding: 8px 12px; border-radius: 5px; overflow-wrap: anywhere; }
.tools input { flex: 1; min-width: 0; border: 1px solid #c9c1ae; padding: 10px; font-size: 16px; }
.choices { max-height: min(36vh, 320px); overflow: auto; display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 260px), 1fr)); }
.choices label { display: flex; align-items: center; gap: 8px; padding: 8px; min-height: 44px; cursor: pointer; overflow-wrap: anywhere; }
.choices label:hover, .choices label:focus-within { background: #f0eddf; }
.choices input { flex: none; width: 17px; height: 17px; accent-color: #28695e; }
.choices small, p { color: #686553; }
.choices button { grid-column: 1 / -1; min-height: 44px; }
</style>
