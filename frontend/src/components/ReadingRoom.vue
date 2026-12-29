<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { typeNames } from '../api'
import { change, defaultFolder, follow, library, type Entry } from '../library'
import SavePaper from './SavePaper.vue'

const route = useRoute(), router = useRouter()
const tabs = {saved:'收藏夹',history:'浏览历史',following:'关注的学者'}
const tab = computed(() => route.query.tab === 'history' || route.query.tab === 'following' ? route.query.tab : 'saved')
const folder = ref(''), term = ref(''), draft = ref(''), issue = ref('')
const mode = ref<''|'new'|'rename'|'delete'|'clear'>('')
const entries = computed(() => library.value[tab.value].filter(row =>
  (!folder.value || row.folder === folder.value) && row.title.toLowerCase().includes(term.value.trim().toLowerCase())))
watch(tab, () => { term.value = folder.value = mode.value = '' })
watch(() => library.value.folders, list => { if (!list.includes(folder.value)) folder.value = '' })
function edit(action: typeof mode.value) {
  mode.value = action
  issue.value = ''
  draft.value = action === 'rename' ? folder.value : ''
}
function confirmEdit() {
  const name = draft.value.trim()
  const old = folder.value
  if (mode.value === 'new' || mode.value === 'rename') {
    if (!name || library.value.folders.includes(name)) {
      issue.value = name ? '已有同名收藏夹' : '请输入收藏夹名称'
      return
    }
    if (change(next => {
      if (mode.value === 'new') next.folders.push(name)
      else {
        next.folders = next.folders.map(item => item === old ? name : item)
        next.saved.forEach(row => { if (row.folder === old) row.folder = name })
      }
    })) { folder.value = name; term.value = '' }
  } else if (mode.value === 'delete' && old && old !== defaultFolder) {
    change(next => {
      next.folders = next.folders.filter(item => item !== old)
      next.saved.forEach(row => { if (row.folder === old) row.folder = defaultFolder })
    })
  } else if (mode.value === 'clear') change(next => { next.history = [] })
  mode.value = ''
}
function move(entry: Entry, event: Event) {
  const name = (event.target as HTMLSelectElement).value
  change(next => { const row = next.saved.find(e => e.id === entry.id); if (row) row.folder = name })
}
function remove(entry: Entry) {
  change(next => { next.history = next.history.filter(e => e.id !== entry.id || e.kind !== entry.kind) })
}
function open(entry: Entry) {
  return {name:entry.kind === 'paper' ? 'detail' : 'scholar', params:{id:entry.id}, query:{library:tab.value}}
}
const date = new Intl.DateTimeFormat('zh-CN', {month:'short', day:'numeric', hour:'2-digit', minute:'2-digit'})
</script>

<template>
  <div class="room">
    <nav aria-label="个人资料库">
      <button v-for="(label,k) in tabs" :key="k" :aria-pressed="tab === k"
        @click="router.push({name:'account',query:{tab:k}})">{{ label }} <span>{{ library[k].length }}</span></button>
    </nav>
    <div class="tools">
      <template v-if="tab === 'saved'">
        <select v-model="folder" aria-label="选择收藏夹" @change="edit('')">
          <option value="">全部收藏</option>
          <option v-for="name in library.folders" :key="name">{{ name }}</option>
        </select>
        <button @click="edit('new')">＋ 新建收藏夹</button>
        <template v-if="folder && folder !== defaultFolder">
          <button @click="edit('rename')">重命名</button>
          <button @click="edit('delete')">删除收藏夹</button>
        </template>
      </template>
      <button v-if="tab === 'history' && library.history.length" @click="edit('clear')">清空历史</button>
      <input v-model="term" type="search" :aria-label="'搜索' + tabs[tab]" :placeholder="tab === 'following' ? '搜索学者姓名' : '搜索标题或姓名'">
    </div>
    <form v-if="mode" @submit.prevent="confirmEdit" @keydown.esc="edit('')">
      <span v-if="mode === 'clear'">清空全部浏览历史？</span>
      <span v-else-if="mode === 'delete'">删除「{{ folder }}」？其中的成果会移回默认收藏夹。</span>
      <input v-else v-model="draft" aria-label="收藏夹名称" maxlength="40" placeholder="收藏夹名称" required>
      <button class="confirm">确认</button>
      <button type="button" @click="edit('')">取消</button>
      <span v-if="issue" role="alert">{{ issue }}</span>
    </form>
    <article v-for="row in entries" :key="row.kind + row.id">
      <div>
        <div class="meta">
          <span>{{ row.kind === 'scholar' ? '学者' : typeNames[row.type || ''] }}</span>
          <span v-if="row.year">{{ row.year }}</span>
          <time v-if="tab === 'history'">{{ date.format(row.time) }}</time>
        </div>
        <h2><RouterLink :to="open(row)">{{ row.title }}</RouterLink></h2>
        <select v-if="tab === 'saved'" :value="row.folder" :aria-label="'移动收藏 ' + row.title" @change="move(row, $event)">
          <option v-for="name in library.folders" :key="name">{{ name }}</option>
        </select>
      </div>
      <div class="controls">
        <SavePaper v-if="row.kind === 'paper'" :entry="row"/>
        <button v-if="tab === 'history'" @click="remove(row)">移除</button>
        <button v-if="tab === 'following'" @click="follow(row.id,row.title)">取消关注</button>
      </div>
    </article>
    <div v-if="!entries.length" class="blank">
      <p>{{ term ? '没有找到匹配的记录' : tab === 'saved' ? '收藏夹里还没有成果' : tab === 'history' ? '还没有浏览记录' : '还没有关注学者' }}</p>
      <RouterLink :to="tab === 'following' ? '/?finder=1' : '/'">{{ tab === 'following' ? '查找学者' : '发现成果' }} →</RouterLink>
    </div>
  </div>
</template>

<style scoped>
.room { min-width:0; }
nav, .tools, form, article, .meta, .controls { display:flex; align-items:center; gap:12px; flex-wrap:wrap; }
nav { gap:clamp(12px,3vw,40px); border-bottom:1px solid var(--line); }
button, input, select { background:none; color:var(--accent); font-size:14px; border:0; padding:6px 0; max-width:100%; }
nav button { color:var(--muted); font:600 21px/1.5 'Songti SC',serif; padding:0 0 12px; border-bottom:2px solid transparent; }
nav button[aria-pressed=true] { color:var(--ink); border-color:var(--ink); }
nav span { font:16px Georgia,serif; color:var(--accent); }
.tools { padding:18px 0; }
.tools input, .tools select, form input { border:1px solid var(--line); padding:8px 10px; color:var(--ink); }
.tools select { max-width:175px; }
.tools input { margin-left:auto; min-width:0; }
form { padding-bottom:18px; }
.confirm { background:var(--ink); color:var(--paper); padding:7px 15px; }
article { display:grid; grid-template-columns:minmax(0,1fr) auto; align-items:start; border-top:1px solid var(--line); padding:21px 0; }
.meta { font-size:14px; color:var(--muted); }
h2 { font:600 21px/1.45 Georgia,'Songti SC',serif; margin:5px 0; overflow-wrap:anywhere; }
a:hover, button:hover { text-decoration:underline; text-underline-offset:4px; }
.controls { flex-direction:column; }
.blank { padding:36px 0; border-top:1px solid var(--line); }
.blank a { color:var(--accent); }
@media(max-width:650px) {
 nav button { font-size:16px; }
 nav span { font-size:13px; }
 .tools input { width:100%; }
 h2 { font-size:18px; }
 .tools select { max-width:145px; }
}
</style>
