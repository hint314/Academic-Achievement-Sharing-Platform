<script setup lang="ts">
import { computed } from 'vue'
import { personal, library, savePaper, type Entry } from '../library'
const props = defineProps<{ entry: Entry }>()
const saved = computed(() => library.value.saved.some(e => e.id === props.entry.id))
</script>

<template>
  <button v-if="personal" class="bookmark" type="button" :aria-pressed="saved"
    :aria-label="(saved ? '取消收藏 ' : '收藏 ') + entry.title" @click="savePaper(entry)">
    <svg aria-hidden="true" width="16" height="19" viewBox="0 0 16 20" stroke="currentColor" stroke-width="1.4" :fill="saved ? 'currentColor' : 'none'">
      <path d="M2 2 H14 V18 L8 14 L2 18 Z"/>
    </svg>
    {{ saved ? '已收藏' : '收藏' }}
  </button>
</template>

<style scoped>
.bookmark { display:inline-flex; align-items:center; gap:5px; padding:6px 0; border:0; color:var(--accent); background:none; font-size:14px; flex:none; }
.bookmark:hover { text-decoration:underline; text-underline-offset:4px; }
</style>
