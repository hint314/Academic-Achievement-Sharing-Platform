<script setup lang="ts">
import { onUnmounted, ref } from 'vue'
import { auth } from '../auth'
import { ApiError, readPaper } from '../api'

const props = defineProps<{ id: string; hasAbstract: boolean }>()
const text = ref(''), error = ref('')
const busy = ref(false), cached = ref(false), open = ref(true)
const controller = new AbortController()
onUnmounted(() => controller.abort())

async function read() {
  if (!auth.session || busy.value) return
  if (text.value && !error.value) { open.value = !open.value; return }
  text.value = error.value = ''
  busy.value = open.value = true
  try {
    await readPaper(props.id, auth.session.csrf_token, controller.signal, (chunk, hit) => {
      text.value += chunk
      cached.value = hit
    })
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : '连接中断，解读未完成，请重试'
  } finally { busy.value = false }
}
</script>

<template>
  <aside class="reading" aria-label="AI 论文解读">
    <div class="top">
      <strong>✦ AI 论文解读</strong>
      <button v-if="auth.session" type="button" class="secondary-button" :disabled="busy" @click="read">
        {{ busy ? '正在解读…' : error ? '重新解读' : text ? (open ? '收起解读' : '展开解读') : '开始解读' }}
      </button>
      <RouterLink v-else :to="{ name:'login', query:{next:$route.fullPath} }">登录后解读 →</RouterLink>
    </div>
    <small>{{ hasAbstract ? '通义千问基于公开题名和摘要生成，请以原文为准。' : '暂无摘要，通义千问仅解释题名和术语，无法判断研究结论。' }}
      {{ cached ? '已复用本版解读' : '' }}</small>
    <div v-if="open && text" class="output">{{ text }}</div>
    <div v-if="error" role="alert">{{ error }}</div>
  </aside>
</template>

<style scoped>
.reading { margin: 20px 0; padding: 16px 20px; background: var(--paper); border: 1px solid var(--line); border-left: 3px solid var(--accent); }
.top { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between; color: var(--accent); }
small { display: block; margin-top: 8px; color: var(--muted); }
.output { margin-top: 14px; line-height: 1.85; white-space: pre-wrap; overflow-wrap: anywhere; }
</style>
