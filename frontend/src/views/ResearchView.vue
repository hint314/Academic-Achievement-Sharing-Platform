<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { ApiError, get, type Detail, type PublicScholar } from '../api'
import AchievementDetail from './AchievementDetail.vue'
import ScholarProfile from './ScholarProfile.vue'

const route = useRoute()
const detail = ref<Detail>()
const person = ref<PublicScholar>()
const error = ref('')
const retry = ref(0)
const search = computed(() => {
  const { from: _from, ...query } = route.query
  return { name: 'search', query }
})
const previous = computed(() => {
  const id = route.query.from
  if (route.name === 'scholar' && typeof id === 'string' && /^\d+$/.test(id))
    return { name: 'detail', params: { id }, query: search.value.query }
})

watch([() => route.name, () => route.params.id, retry], async ([name, id], _, onCleanup) => {
  let current = true
  onCleanup(() => { current = false })
  detail.value = person.value = undefined
  error.value = ''
  if (typeof id !== 'string' || !/^\d+$/.test(id)) {
    error.value = '链接中的编号无效，请从成果发现重新进入。'
    return
  }
  try {
    if (name === 'detail') {
      const data = await get<Detail>('/achievements/' + id)
      if (current) detail.value = data
    } else if (name === 'scholar') {
      const data = await get<PublicScholar>('/scholars/' + id)
      if (current) person.value = data
    }
  } catch (e) {
    if (current) error.value = e instanceof ApiError && e.status === 404
      ? e.message : '暂时无法加载，请稍后重试。'
  }
}, { immediate: true })
</script>

<template>
  <div class="research">
    <div class="trail" :class="{ fresco: route.name === 'detail' }">
      <RouterLink :to="search" aria-label="返回成果发现">成果发现</RouterLink>
      <template v-if="previous">
        <span>›</span><RouterLink :to="previous">成果详情</RouterLink>
      </template>
      <span>›</span>{{ route.name === 'detail' ? '成果详情' : '学者门户' }}
    </div>
    <div v-if="error" class="error" role="alert">
      {{ error }} <button class="secondary-button" @click="retry++">重试</button>
    </div>
    <AchievementDetail v-else-if="detail" :detail="detail" />
    <ScholarProfile v-else-if="person" :person="person" :key="person.id" />
    <div v-else class="loading" role="status">正在加载…</div>
  </div>
</template>
