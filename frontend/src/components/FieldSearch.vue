<script setup lang="ts">
defineProps<{ secondary: boolean }>()
defineEmits<{ select: [include: boolean] }>()
</script>

<template>
  <div class="scope" role="group" aria-label="领域匹配范围">
    <button type="button" :aria-pressed="!secondary" @click="$emit('select',false)">仅主要领域</button>
    <button type="button" :aria-pressed="secondary" @click="$emit('select',true)">包含交叉研究</button>
  </div>
</template>

<style scoped>
.scope { display:grid; grid-template-columns:1fr 1fr; grid-column:1/-1; }
.scope button { padding:6px 3px; }
.scope button[aria-pressed=true] { color:var(--paper); background:var(--ink); border-color:var(--ink); }
</style>
