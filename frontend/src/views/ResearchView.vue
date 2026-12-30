<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { visit, paperEntry, personal } from '../library'
import { searchQuery } from '../research'
import { ApiError, get, type Detail, type PublicScholar } from '../api'
import AchievementDetail from './AchievementDetail.vue'
import ScholarProfile from './ScholarProfile.vue'

const route = useRoute()
const detail = ref<Detail>()
const person = shallowRef<PublicScholar>()
const error = ref('')
const retry = ref(0)
const search = computed(() => ({ name: 'search', query: searchQuery(route.query) }))
const previous = computed(() => {
  const id = route.query.from
  if (typeof id !== 'string' || !/^[1-9]\d*$/.test(id)) return
  if (route.name === 'scholar') return { name: 'detail', params: { id }, query: search.value.query }
  return { name: 'scholar', params: { id }, query: { ...search.value.query, portal_type: route.query.portal_type } }
})

watch([() => route.name, () => route.params.id, retry], async ([name, id], _, onCleanup) => {
  const controller = new AbortController()
  const { signal } = controller
  onCleanup(() => controller.abort())
  detail.value = person.value = undefined
  error.value = ''
  if (typeof id !== 'string' || !/^\d+$/.test(id)) {
    error.value = '链接中的编号无效，请从成果发现重新进入。'
    return
  }
  try {
    if (name === 'detail') {
      const data = await get<Detail>('/achievements/' + id, signal)
      if (!signal.aborted) { detail.value = data; visit(paperEntry(data)) }
    } else if (name === 'scholar') {
      const data = await get<PublicScholar>('/scholars/' + id, signal)
      if (!signal.aborted) {
        person.value = data
        visit({ id:data.id, kind:'scholar', title:data.name, time:Date.now() })
      }
    }
  } catch (e) {
    if (!signal.aborted) error.value = e instanceof ApiError && e.status === 404
      ? e.message : '暂时无法加载，请稍后重试。'
  }
}, { immediate: true })
</script>

<template>
  <div class="research">
    <div role="navigation" aria-label="页面路径" class="trail">
      <RouterLink v-if="personal && route.query.library" :to="{name:'account',query:{tab:route.query.library}}">‹ 返回我的书房</RouterLink>
      <RouterLink v-else :to="search"><span aria-hidden="true">‹</span> 返回成果发现</RouterLink>
      <template v-if="previous">
        <span aria-hidden="true">/</span>
        <RouterLink :to="previous">{{ previous.name === 'detail' ? '返回成果详情' : '返回学者门户' }}</RouterLink>
      </template>
      <span aria-hidden="true">/</span>{{ route.name === 'detail' ? '成果详情' : '学者门户' }}
    </div>
    <div v-if="error" class="error" role="alert">
      {{ error }} <button class="secondary-button" @click="retry++">重试</button>
    </div>
    <AchievementDetail v-else-if="detail" :detail="detail" />
    <ScholarProfile v-else-if="person" :person="person" :key="person.id" />
    <div v-else class="loading" role="status">正在加载…</div>
  </div>
</template>
