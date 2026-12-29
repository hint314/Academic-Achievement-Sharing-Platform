<script setup lang="ts">
import { computed, onUnmounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { type Detail, type FullText, get, paperFile, ApiError } from '../api'
import { publicUrl } from '../research'

const props = defineProps<{ detail: Detail }>()
const route = useRoute()
const path = '/achievements/' + props.detail.id + '/fulltext'
const links = ref<FullText>()
const loading = ref(true), error = ref(''), downloading = ref(false)
const controller = new AbortController()
onUnmounted(() => controller.abort())
const doi = computed(() => {
  const value = String(props.detail.type_details.doi || '').replace(/^https?:\/\/doi\.org\//i,'')
  return /^10\.\d+\//.test(value) ? 'https://doi.org/' + encodeURIComponent(value).replace(/%2F/g, '/') : ''
})
const read = (format:string) => ({name:'reader', params:{id:props.detail.id}, query:{...route.query, format}})
async function find() {
  loading.value = true
  error.value = ''
  try {
    links.value = await get<FullText>(path)
  } catch { error.value = '暂时无法核对开放版本。' }
  finally { loading.value = false }
}
async function download() {
  downloading.value = true
  error.value = ''
  try {
    const url = URL.createObjectURL(await paperFile(path,controller.signal))
    const a = document.createElement('a')
    a.href = url
    a.download = 'AASP-' + props.detail.id + '.pdf'
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 60000)
  } catch (e) {
    error.value = e instanceof ApiError ? e.message : '下载失败，请尝试来源网站。'
  } finally { downloading.value = false }
}
if (props.detail.synthetic) { loading.value = false; error.value = "模拟论文未提供原文。" } else void find()
</script>

<template>
  <aside class="fulltext" aria-label="论文全文">
    <div class="options">
      <strong>论文全文</strong>
      <span v-if="loading" role="status">正在查找开放版本…</span>
      <template v-if="links">
        <RouterLink v-if="links.pdf" class="read" :to="read('pdf')">阅读 PDF</RouterLink>
        <RouterLink v-if="links.pdf || links.html?.startsWith('https://europepmc.org/articles/')" :to="read('html')">HTML 全文</RouterLink>
        <button v-if="links.pdf" :disabled="downloading" @click="download">{{ downloading ? '下载中…' : '下载 PDF' }}</button>
        <a v-if="publicUrl(links.source)" :href="publicUrl(links.source)" target="_blank" rel="noopener noreferrer">来源 PDF ↗</a>
        <a v-if="publicUrl(links.html)" :href="publicUrl(links.html)" target="_blank" rel="noopener noreferrer">开放来源 ↗</a>
      </template>
      <a v-if="doi" :href="doi" target="_blank" rel="noopener noreferrer">出版商 ↗</a>
    </div>
    <small v-if="links && !links.pdf">{{ links.html || links.source ? '暂无可在站内打开的 PDF，可查看来源提供的版本。' : '暂未找到开放全文。部分出版商可能要求订阅或机构登录。' }}</small>
    <small v-if="error" role="alert">{{ error }} <button v-if="!links && !detail.synthetic" @click="find">重试</button></small>
  </aside>
</template>

<style scoped>
.fulltext { margin:20px 0; padding:16px 0; border-block:1px solid var(--line); }
.options { display:flex; flex-wrap:wrap; align-items:center; gap:10px 18px; font-size:14px; }
strong { font-size:16px; margin-right:6px; }
a,button { background:none; color:var(--accent); padding:0; border:0; font-weight:600; }
.read { background:var(--ink); color:var(--paper); padding:8px 16px; border-radius:4px; }
small { display:block; margin-top:8px; color:var(--muted); }
</style>
