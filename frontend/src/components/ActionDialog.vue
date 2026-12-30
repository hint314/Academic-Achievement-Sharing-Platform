<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'

defineProps<{ title:string; busy:boolean; error?:string }>()
defineEmits<{ cancel:[] }>()
const box = ref<HTMLDialogElement>()
onMounted(() => {
  box.value?.showModal()
  box.value?.querySelector<HTMLElement>('textarea, button[type=button]')?.focus()
})
onBeforeUnmount(() => box.value?.close())
</script>
<template>
  <dialog ref="box" :aria-label="title" :aria-busy="busy" @cancel.prevent="!busy && $emit('cancel')">
    <h2>{{ title }}</h2>
    <p v-if="error" class="form-error" role="alert">{{ error }}</p>
    <slot />
  </dialog>
</template>
<style scoped>
dialog { width:min(32rem,calc(100% - 28px)); max-height:85dvh; overflow:auto; margin:auto; padding:clamp(16px,4vw,26px); border:1px solid var(--line); border-radius:6px; background:var(--surface); color:var(--ink); overflow-wrap:anywhere; }
dialog::backdrop { background:rgb(22 32 27 / 48%); }
dialog h2 { font:600 21px/1.45 var(--serif); margin:0 0 16px; }
dialog :deep(fieldset) { min-width:0; border:0; margin:0; padding:0; }
dialog :deep(textarea) { display:block; width:100%; margin:6px 0 12px; padding:8px; font:inherit; color:inherit; background:var(--paper); border:1px solid var(--control-edge); }
dialog :deep(button) { min-height:44px; }
</style>
