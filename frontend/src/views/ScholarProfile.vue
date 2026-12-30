<script setup lang="ts">
import SavePaper from '../components/SavePaper.vue'
import { paperEntry, personal, library, follow, myPortals } from '../library'
import ScholarNetwork from '../components/ScholarNetwork.vue'
import { computed, nextTick, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { typeNames, type PublicScholar } from '../api'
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
const authorized = computed(() => myPortals.value?.some(p => p.id === props.person.portal_id))
const following = computed(() => library.value.following.some(row => row.id === props.person.id))
const groups = computed(() => {
  const grouped = new Map<string, PublicScholar['items']>()
  for (const item of props.person.items) {
    const rows = grouped.get(item.achievement_type)
    if (rows) rows.push(item)
    else grouped.set(item.achievement_type, [item])
  }
  return grouped
})
const categories = computed(() => Object.entries(typeNames).map(([key, label]) => ({
  key, label, count: groups.value.get(key)?.length ?? 0,
})))
const results = computed(() => kind.value ? groups.value.get(kind.value) ?? [] : props.person.items)
const batch = 30
// 仅在当前历史条目保留展开位置，浏览器后退时仍能找到原成果。
const saved = history.state?.portalRows
const limit = ref<number>(saved?.id === props.person.id && saved.kind === kind.value ? saved.limit : batch)
watch(kind, () => {
  limit.value = batch
  history.replaceState({ ...history.state, portalRows: null }, '')
})
const cards = ref<HTMLElement>()
async function showMore() {
  const firstNew = limit.value
  limit.value += batch
  const portalRows = { id: props.person.id, kind: kind.value, limit: limit.value }
  history.replaceState({ ...history.state, portalRows }, '')
  await nextTick()
  cards.value?.querySelectorAll<HTMLAnchorElement>('.result-card h2 a')[firstNew]?.focus({ preventScroll: true })
}
</script>

<template>
  <header class="scholar-banner fresco">
    <img v-if="person.profile?.avatar" :src="person.profile.avatar" class="monogram portrait" alt="学者头像">
    <div v-else class="monogram" aria-hidden="true">{{ Array.from(person.name)[0] }}</div>
    <div>
      <h1>{{ person.name }}</h1>
      <p v-if="person.profile">{{ [person.profile.organization, person.profile.position].filter(Boolean).join(' · ') }}</p>
      <div class="profile-links">
        <RouterLink :to="{name:'graph',query:{mode:'scholar',id:person.id}}">学者合作图谱 ↗</RouterLink>
        <span v-if="!person.profile">{{ person.claimed ? '已认领' : '未认领' }}</span>
        <a v-if="publicUrl(person.homepage_url)" :href="publicUrl(person.homepage_url)"
          target="_blank" rel="noopener noreferrer">个人主页 ↗</a>
      </div>
    </div>
    <button v-if="personal && authorized === false" class="follow" :aria-pressed="following"
      @click="follow(person.id,person.name)">{{ following ? '取消关注' : '关注学者' }}</button>
    <RouterLink v-if="!person.claimed" :to="'/scholars/' + person.id + '/claim'" class="secondary-button">认领此门户</RouterLink>
    <RouterLink v-else-if="authorized" :to="'/account/portals/' + person.portal_id" class="secondary-button">编辑个人资料</RouterLink>
  </header>
  <section v-if="person.profile" class="about">
    <div>
      <h2>个人简介</h2>
      <p class="bio-text">{{ person.public_bio || '暂无公开简介' }}</p>
      <p v-if="person.interests.length" class="topics">{{ person.interests.join('　/　') }}</p>
    </div>
    <div v-if="person.profile.showContact && (person.profile.email || person.profile.phone)">
      <h2>联系方式</h2>
      <a v-if="person.profile.email" :href="'mailto:' + person.profile.email">{{ person.profile.email }}</a>
      <p v-if="person.profile.phone">{{ person.profile.phone }}</p>
    </div>
  </section>
  <ScholarNetwork :key="person.id" :id="person.id" />
  <div class="category-strip" role="group" aria-label="按成果类型筛选">
    <button :aria-pressed="!kind" @click="selectKind('')"><b>{{ person.items.length }}</b>公开成果</button>
    <button v-for="entry in categories" :key="entry.key" :aria-pressed="kind === entry.key"
      @click="selectKind(entry.key)"><b>{{ entry.count }}</b>{{ entry.label }}</button>
  </div>
  <div :class="{ 'record-grid': !person.profile }">
    <section ref="cards" aria-label="学者成果">
      <h2 class="list-title">{{ typeNames[kind] ?? '全部成果' }}</h2>
      <article v-for="item in results.slice(0, limit)" :key="item.id" v-memo="[item, detailQuery]" class="result-card">
        <div class="record-line">
          <span class="type-label">{{ typeNames[item.achievement_type] }}</span>
          <span>{{ item.year ?? '年份未知' }}</span><span>{{ accessNames[item.open_access_status] }}</span>
          <span v-if="item.synthetic">模拟数据</span>
          <SavePaper :entry="paperEntry(item)" />
        </div>
        <h2><RouterLink :to="{ name: 'detail', params: { id: item.id }, query: detailQuery }">{{ item.title }}</RouterLink></h2>
      </article>
      <button v-if="results.length > limit" class="secondary-button" @click="showMore">
        显示更多成果（{{ limit }} / {{ results.length }}）
      </button>
      <p v-if="!results.length" class="empty" role="status">暂无{{ kind ? '该类型的' : '' }}公开成果</p>
    </section>
    <aside v-if="!person.profile" class="provenance">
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

<style scoped>
.portrait { border-radius:50%; object-fit:cover; }
.about { display:flex; flex-wrap:wrap; gap:24px 60px; margin:30px 0; }
.about > div:first-child { flex:2 1 460px; }
.about > div + div { flex:1 1 240px; }
.about h2 { margin-bottom:10px; }
.about a, .topics { color:var(--accent); }
.about .topics { margin-top:12px; }
</style>
