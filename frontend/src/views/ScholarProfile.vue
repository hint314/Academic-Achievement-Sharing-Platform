<script setup lang="ts">
import ScholarNetwork from '../components/ScholarNetwork.vue'
import { computed, onMounted, ref } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { get, typeNames, type PublicScholar } from '../api'
import { auth, type PortalGrant } from '../auth'
import { accessNames, publicUrl, searchQuery } from '../research'

const props = defineProps<{ person: PublicScholar }>()
const route = useRoute()
const router = useRouter()
const kind = computed(() => {
  const value = route.query.portal_type
  return typeof value === 'string' && Object.hasOwn(typeNames, value) ? value : ''
})
function selectKind(value: string) {
  router.replace({ query: { ...route.query, portal_type: value || undefined } })
}
const detailQuery = computed(() => ({
  ...searchQuery(route.query), from: props.person.id, portal_type: kind.value || undefined,
}))
const authorized = ref(false)
const categories = computed(() => Object.entries(typeNames).map(([key, label]) => ({
  key, label, count: props.person.items.filter(item => item.achievement_type === key).length,
})))
const results = computed(() => props.person.items.filter(item => !kind.value || item.achievement_type === kind.value))
onMounted(async () => {
  if (!props.person.claimed || auth.session?.account.role !== 'SCHOLAR') return
  try {
    const { items } = await get<{ items: PortalGrant[] }>('/me/portals')
    authorized.value = items.some(portal => portal.id === props.person.portal_id)
  } catch { /* 授权读取失败时保留公开内容，隐藏维护入口。 */ }
})
</script>

<template>
  <header class="scholar-banner fresco">
    <div class="monogram" aria-hidden="true">{{ Array.from(person.name)[0] }}</div>
    <div>
      <div class="kicker">学者门户</div>
      <h1>{{ person.name }}</h1>
      <div class="profile-links">
        <span>{{ person.claimed ? '已认领' : '未认领' }}</span>
        <a v-if="publicUrl(person.homepage_url)" :href="publicUrl(person.homepage_url)"
          target="_blank" rel="noopener noreferrer">个人主页 ↗</a>
      </div>
    </div>
    <RouterLink v-if="!person.claimed" :to="'/scholars/' + person.id + '/claim'" class="secondary-button">认领此门户</RouterLink>
    <RouterLink v-else-if="authorized" :to="'/account/portals/' + person.portal_id" class="secondary-button">维护门户</RouterLink>
  </header>
  <ScholarNetwork :key="person.id" :id="person.id" />
  <div class="category-strip" role="group" aria-label="按成果类型筛选">
    <button :aria-pressed="!kind" @click="selectKind('')"><b>{{ person.items.length }}</b>公开成果</button>
    <button v-for="entry in categories" :key="entry.key" :aria-pressed="kind === entry.key"
      @click="selectKind(entry.key)"><b>{{ entry.count }}</b>{{ entry.label }}</button>
  </div>
  <div class="record-grid">
    <section aria-label="学者成果">
      <h2 class="list-title">{{ typeNames[kind] ?? '全部成果' }}</h2>
      <article v-for="item in results" :key="item.id" class="result-card">
        <div class="record-line">
          <span class="type-label">{{ typeNames[item.achievement_type] }}</span>
          <span>{{ item.year ?? '年份未知' }}</span><span>{{ accessNames[item.open_access_status] }}</span>
          <span v-if="item.synthetic">模拟数据</span>
        </div>
        <h2><RouterLink :to="{ name: 'detail', params: { id: item.id }, query: detailQuery }">{{ item.title }}</RouterLink></h2>
      </article>
      <p v-if="!results.length" class="empty" role="status">暂无{{ kind ? '该类型的' : '' }}公开成果</p>
    </section>
    <aside class="provenance">
      <h2>学者简介</h2>
      <p class="bio-text">{{ person.public_bio || '暂无公开简介' }}</p>
      <h2>研究兴趣</h2>
      <ul v-if="person.interests.length" class="interests">
        <li v-for="interest in person.interests" :key="interest">{{ interest }}</li>
      </ul>
      <p v-else>暂无公开研究兴趣</p>
    </aside>
  </div>
</template>
