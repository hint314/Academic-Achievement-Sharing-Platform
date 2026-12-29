<script setup lang="ts">
import FullTextPanel from '../components/FullTextPanel.vue'
import AiReading from '../components/AiReading.vue'
import SavePaper from '../components/SavePaper.vue'
import { paperEntry } from '../library'
import { computed, ref } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { detailNames, typeNames, type Detail } from '../api'
import { accessNames, fragments, publicUrl, searchQuery, updated } from '../research'

const props = defineProps<{ detail: Detail }>()
const route = useRoute()
const copyStatus = ref('')
const sourcePanel = ref<HTMLElement>()
const sources = computed(() => props.detail.sources.map(source => {
  const href = publicUrl(source.url)
  const url = href ? new URL(href) : null
  return { ...source, href, location: url ? url.host + url.pathname : '' }
}))
function showSources() {
  sourcePanel.value?.focus({ preventScroll: true })
  sourcePanel.value?.scrollIntoView({ block: 'start' })
}

// 只展示已约定的公开元数据，避免新加的内部字段被自动渲染。
const fields = computed(() => Object.entries(detailNames).flatMap(([key, label]) => {
  const value = props.detail.type_details[key]
  const text = (Array.isArray(value) ? value : [value])
    .filter(v => typeof v === 'number' || typeof v === 'string' && v.trim())
    .join('、')
  return text ? [{ key, label, text }] : []
}))
const citation = computed(() => {
  const d = props.detail
  const venue = fields.value.find(f => f.key === 'journal_or_conference')?.text
  const doi = fields.value.find(f => f.key === 'doi')?.text
  return [d.authors.map(a => a.name).join(', '), d.title, venue, d.year, doi && 'DOI: ' + doi]
    .filter(Boolean).join('. ')
})
async function copyCitation() {
  try {
    await navigator.clipboard.writeText(citation.value)
    copyStatus.value = '已复制'
  } catch {
    copyStatus.value = '请选中文字手动复制'
  }
}
</script>

<template>
  <div class="record-grid">
    <article class="paper-sheet">
      <div class="record-line">
        <span class="type-label">{{ typeNames[detail.achievement_type] }}</span>
        <span>{{ detail.year ?? '年份未知' }}</span>
        <span>{{ accessNames[detail.open_access_status] }}</span>
        <span v-if="detail.synthetic">模拟数据</span>
          <SavePaper :entry="paperEntry(detail)" />
        <RouterLink v-if="detail.achievement_type === 'paper' && !detail.synthetic" :to="{name:'graph',query:{mode:'paper',id:detail.id}}">论文关联图谱 ↗</RouterLink>
      </div>
      <h1>{{ detail.title }}</h1>
      <div class="author-list" aria-label="关联学者">
        <RouterLink v-for="author in detail.authors" :key="author.id"
          :to="{ name: 'scholar', params: { id: author.id }, query: { ...searchQuery(route.query), from: detail.id } }">
          {{ author.name }}
        </RouterLink>
        <span v-if="!detail.authors.length">暂无关联学者</span>
      </div>
      <div class="edition">
        <button class="source-jump" aria-controls="record-sources" @click="showSources">
          查看来源（{{ sources.length }}）<span aria-hidden="true">↓</span>
        </button>
        <span>公开版本 <b>v{{ detail.version }}</b></span>
        <span>更新于 <time :datetime="detail.updated_at">{{ updated(detail.updated_at) }}</time></span>
      </div>
      <FullTextPanel v-if="detail.achievement_type === 'paper'" :key="detail.id" :detail="detail" />
      <AiReading v-if="detail.achievement_type === 'paper'" :key="detail.id" :id="detail.id" :has-abstract="!!detail.abstract?.trim()" />
      <section v-if="detail.abstract">
        <h2>摘要</h2>
        <p class="bio-text"><template v-for="(part, i) in fragments(detail.abstract, route.query)" :key="i"><mark v-if="i % 2">{{ part }}</mark><template v-else>{{ part }}</template></template></p>
      </section>
      <section>
        <h2>成果信息</h2>
        <dl class="metadata">
          <template v-if="detail.fields?.length"><dt>研究领域</dt><dd>{{ detail.fields.join('、') }}</dd></template>
          <dt>成果编号</dt><dd>{{ detail.id }}</dd>
          <template v-for="field in fields" :key="field.key">
            <dt>{{ field.label }}</dt><dd><a v-if="field.key === 'doi' && /^10\.\d+\//.test(field.text)" class="doi"
              :href="'https://doi.org/' + encodeURI(field.text)" target="_blank" rel="noopener noreferrer">{{ field.text }} ↗</a>
              <template v-else>{{ field.text }}</template></dd>
          </template>
        </dl>
      </section>
      <section class="citation">
        <h2>引用格式</h2>
        <div><p>{{ citation }}</p>
          <button type="button" class="secondary-button" @click="copyCitation">复制引用</button>
        </div>
        <small role="status">{{ copyStatus }}</small>
      </section>
    </article>
    <aside ref="sourcePanel" id="record-sources" class="provenance" tabindex="-1" aria-labelledby="sources-title">
      <h2 id="sources-title">来源与追溯</h2>
      <section v-for="(source, index) in sources" :key="index">
        <a v-if="source.href" :href="source.href" target="_blank" rel="noopener noreferrer">
          {{ source.name.trim() || '未命名来源' }} <span aria-hidden="true">↗</span>
        </a>
        <template v-else><strong>{{ source.name.trim() || '未命名来源' }}</strong><p>暂无可用来源链接</p></template>
        <p v-if="source.location" class="source-location">{{ source.location }}</p>
        <p>获取于 <time :datetime="source.ingested_at">{{ updated(source.ingested_at) }}</time></p>
      </section>
      <p v-if="!sources.length">暂无公开来源</p>
    </aside>
  </div>
</template>
