<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import SearchView from './SearchView.vue'
import ScholarFinder from '../components/ScholarFinder.vue'
import { searchQuery } from '../research'

const route = useRoute()
const people = computed(() => route.query.finder === '1')
const draft = ref('')
const lastPerson = ref({ name:'', page:'', org:'', field:'' })
watch(() => route.fullPath, () => {
  if (people.value) {
    lastPerson.value = { name: String(route.query.scholar_q || ''), page: String(route.query.scholar_page || ''),
      org:String(route.query.scholar_org || ''), field:String(route.query.scholar_field || '') }
  }
  draft.value = ''
}, { immediate:true })
const papers = computed(() => {
  const { finder, scholar_q, scholar_page, scholar_org, scholar_field, ...rest } = searchQuery(route.query)
  return rest
})
const scholars = computed(() => {
  const typed = draft.value.trim()
  return { ...papers.value, finder:'1', scholar_q:(typed || lastPerson.value.name).slice(0,100) || undefined,
    scholar_org:lastPerson.value.org || undefined, scholar_field:lastPerson.value.field || undefined,
    scholar_page: typed ? undefined : lastPerson.value.page || undefined }
})
</script>

<template>
  <div class="research discovery">
    <nav class="switch" aria-label="检索对象">
      <RouterLink :to="{name:'search',query:papers}" :aria-current="people ? undefined : 'page'">找成果</RouterLink>
      <RouterLink :to="{name:'search',query:scholars}" :aria-current="people ? 'page' : undefined">找学者</RouterLink>
    </nav>
    <ScholarFinder v-if="people" />
    <SearchView v-else @draft="draft = $event" />
  </div>
</template>
<style scoped>
.switch { display:flex; gap:32px; margin:0 0 10px; border-bottom:1px solid var(--line); }
.switch a { padding:6px 0 10px; color:var(--muted); margin-bottom:-1px; border-bottom:3px solid transparent; }
.switch [aria-current=page] { color:var(--ink); font-weight:600; border-color:var(--accent); }
.switch a:hover { color:var(--accent); }
@media(min-width:901px) {
  .switch { margin-left:calc(max(264px,25%) + 5vw); }
}
</style>
