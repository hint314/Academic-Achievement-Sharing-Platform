<script setup lang="ts">
import { ref } from 'vue'
import { get } from '../api'
import { searchQuery } from '../research'
import { useRoute } from 'vue-router'

const route = useRoute()
const term = ref(''), submitted = ref(''), pending = ref(false), error = ref('')
const result = ref<{ items: { id: string; name: string; count: number }[]; total: number; page: number }>()
async function find(page = 1) {
  if (pending.value) return
  if (page === 1) submitted.value = term.value.trim()
  if (!submitted.value) return
  pending.value = true
  error.value = ''
  try {
    result.value = await get('/scholars?' + new URLSearchParams({ q: submitted.value, page: String(page) }))
  } catch {
    error.value = '学者检索失败，请稍后重试。'
  } finally { pending.value = false }
}
</script>
<template>
  <RouterLink class="source-link" :to="{ name: 'search', query: { ...searchQuery(route.query), include_secondary: 'true', page: undefined } }">
    跨领域检索（含辅助领域）
  </RouterLink>
  <details class="finder">
    <summary>按姓名查找学者</summary>
    <form @submit.prevent="find()">
      <input v-model="term" aria-label="学者姓名" placeholder="输入姓名或其中一部分" maxlength="100" required>
      <button class="primary" :disabled="pending || !term.trim()">检索学者</button>
    </form>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-else-if="pending" role="status">正在查询公开门户…</p>
    <template v-else-if="result">
      <p role="status">“{{ submitted }}”匹配到 {{ result.total }} 位有公开成果的学者</p>
      <RouterLink v-for="s in result.items" :key="s.id" class="scholar"
        :to="{ name: 'scholar', params: { id: s.id }, query: searchQuery(route.query) }">
        <strong>{{ s.name }}</strong><span>{{ s.count }} 项公开成果 →</span>
      </RouterLink>
      <div v-if="result.total > 10" class="pagination">
        <button :disabled="result.page === 1" @click="find(result.page - 1)">上一页</button>
        <span>第 {{ result.page }} 页</span>
        <button :disabled="result.page * 10 >= result.total || result.page >= 10000" @click="find(result.page + 1)">下一页</button>
      </div>
    </template>
  </details>
</template>
<style scoped>
.finder { margin: 12px 0 18px; overflow-wrap: anywhere; }
summary { cursor: pointer; }
form,.scholar { display:flex; flex-wrap:wrap; align-items:center; gap:12px; padding:12px 0; }
input { flex:1; min-width:0; padding:10px; }
.scholar { justify-content:space-between; border-bottom:1px solid #d9d4cb; }
</style>
