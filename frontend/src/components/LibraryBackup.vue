<script setup lang="ts">
import { computed, ref, shallowRef, watch } from 'vue'
import { auth } from '../auth'
import { change, defaultFolder, library, canBackup, type Entry, type Library } from '../library'
import { typeNames } from '../api'

const owner = computed(() => auth.session?.account.id)
const format = 'aasp-library-v1'
const maxBytes = 8 * 1024 * 1024
const preview = shallowRef<{ data:Library; duplicates:number; skipped:number }>()
const issue = ref(''), notice = ref(''), reading = ref(false)
let version = 0
function reset() {
  version++
  preview.value = undefined
  issue.value = notice.value = ''
  reading.value = false
}
watch([owner, library], reset, {flush:'sync'})
function backup() {
  reset()
  if (!canBackup.value || !owner.value) return
  const data = new Blob([JSON.stringify({format, owner:owner.value, library:library.value})], {type:'application/json'})
  if (data.size > maxBytes) { issue.value = '书房超过 8 MiB，无法生成可导入的备份。'; return }
  const a = document.createElement('a')
  a.href = URL.createObjectURL(data)
  a.download = '知源书房-' + new Date().toISOString().slice(0,10) + '.json'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 10000)
}
function validate(value: unknown): asserts value is Library {
  const data = value as Library
  const invalid = () => { throw new Error('备份内容无效，请使用完整的书房导出文件。') }
  if (!data || !Array.isArray(data.folders) || !data.folders.includes(defaultFolder) ||
    data.folders.some(f => typeof f !== 'string' || !f.trim() || f.length > 40)) invalid()
  const folders = new Set(data.folders)
  for (const k of ['saved','following','history'] as const) {
    if (!Array.isArray(data[k])) invalid()
    for (const row of data[k]) {
      if (!row || typeof row.id !== 'string' || !/^[1-9][0-9]{0,19}$/.test(row.id) ||
        !['paper','scholar'].includes(row.kind) || typeof row.title !== 'string' || !row.title.trim() ||
        !Number.isSafeInteger(row.time) || row.time < 0 || row.time > 8640000000000000 ||
        (row.type !== undefined && (typeof row.type !== 'string' || !Object.hasOwn(typeNames,row.type))) ||
        (row.year != null && !Number.isInteger(row.year)) ||
        (k === 'saved' && (row.kind !== 'paper' || !folders.has(row.folder || ''))) ||
        (k === 'following' && row.kind !== 'scholar')) invalid()
    }
  }
}
function merge(incoming: Library) {
  const data: Library = {folders: [...new Set([...library.value.folders,...incoming.folders])], saved:[], following:[], history:[]}
  let duplicates = 0, skipped = 0
  const key = (e:Entry) => e.kind + ':' + e.id
  for (const k of ['saved','following','history'] as const) {
    data[k] = [...library.value[k]]
    const seen = new Set(data[k].map(key))
    for (const row of incoming[k]) {
      if (seen.has(key(row))) { duplicates++; continue }
      seen.add(key(row))
      if (k === 'history' && data.history.length >= 200) { skipped++; continue }
      const {id,kind,title,time,year,type} = row
      data[k].push({id,kind,title,time,year,type,folder:k === 'saved' ? row.folder : undefined})
    }
  }
  data.history.sort((a,b) => b.time - a.time)
  return { data, duplicates, skipped }
}
async function selectFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  reset()
  if (!file) return
  if (file.size > maxBytes) { issue.value = '文件不能超过 8 MiB。'; return }
  const run = version
  reading.value = true
  try {
    const text = await file.text()
    if (run !== version) return
    const parsed = JSON.parse(text)
    if (parsed?.format !== format) throw new Error('不支持的备份版本。')
    if (!owner.value || parsed.owner !== owner.value) throw new Error('此备份属于其他账号，未导入。')
    validate(parsed.library)
    preview.value = merge(parsed.library)
  } catch (e) {
    if (run === version) issue.value = e instanceof SyntaxError ? '文件不是有效的 JSON。' : (e as Error).message
  } finally { if (run === version) reading.value = false }
}
function restore() {
  const plan = preview.value
  if (!plan) return
  if (change(next => Object.assign(next,plan.data))) notice.value = '已合并书房，原有记录均已保留。'
}
</script>
<template>
  <details class="backup" @toggle="!($event.target as HTMLDetailsElement).open && reset()">
    <summary>备份与恢复</summary>
    <p>文件含账号编号、收藏夹、收藏、历史和关注，请妥善保管。仅限同账号本地导入，不上传服务器。</p>
    <button class="secondary-button" :disabled="!canBackup || reading" @click="backup">导出书房 JSON</button>
    <label>选择备份文件（最多 8 MiB）<input type="file" accept=".json,application/json" @change="selectFile"></label>
    <p v-if="issue" role="alert" class="form-error">{{ issue }}</p>
    <p v-if="reading || notice" role="status">{{ reading ? '正在读取…' : notice }}</p>
    <template v-if="preview">
      <p role="status">将新增 {{ preview.data.folders.length - library.folders.length }} 个收藏夹、{{ preview.data.saved.length - library.saved.length }} 条收藏、{{ preview.data.history.length - library.history.length }} 条历史、{{ preview.data.following.length - library.following.length }} 位关注。重复 {{ preview.duplicates }} 条保留本机版本，历史上限 200 条，超限跳过 {{ preview.skipped }} 条。</p>
      <button class="primary" @click="restore">确认合并</button>
      <button class="secondary-button" @click="reset">取消导入</button>
    </template>
  </details>
</template>
<style scoped>
.backup { margin-bottom:12px; overflow-wrap:anywhere; }
summary { cursor:pointer; color:var(--accent); min-height:44px; padding:10px 0; }
p,label { display:block; margin:8px 0; }
button,input { min-height:44px; max-width:100%; margin-right:8px; }
input { display:block; padding:8px 0; }
</style>
