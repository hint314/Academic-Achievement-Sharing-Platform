<script setup lang="ts">
import { ref } from 'vue'
import type { ProfileExtras } from '../api'
const fields = defineModel<ProfileExtras>({required:true})
const emit = defineEmits<{ processing: [value:boolean] }>()
const file = ref<HTMLInputElement>()
const error = ref('')
const processing = ref(false)

async function upload(event: Event) {
  const input = event.target as HTMLInputElement
  const image = input.files?.[0]
  if (!image) return
  input.value = ''
  error.value = ''
  if (!['image/png','image/jpeg','image/webp'].includes(image.type) || image.size > 5 * 1024 * 1024) {
    error.value = '请选择 5 MB 以内的 JPG、PNG 或 WebP 图片'
    return
  }
  processing.value = true
  emit('processing', true)
  try {
    const bitmap = await createImageBitmap(image)
    const canvas = document.createElement('canvas')
    const size = Math.min(bitmap.width,bitmap.height)
    canvas.width = canvas.height = 320
    const context = canvas.getContext('2d')!
    context.drawImage(bitmap,(bitmap.width-size)/2,(bitmap.height-size)/2,size,size,0,0,320,320)
    bitmap.close()
    fields.value.avatar = canvas.toDataURL('image/webp',0.9)
  } catch { error.value = '无法读取图片，请换一张重试。' }
  finally { processing.value = false; emit('processing',false) }
}
</script>
<template>
  <div class="picture">
    <img v-if="fields.avatar" :src="fields.avatar" alt="头像预览">
    <span v-else>头像</span>
    <input ref="file" hidden type="file" accept="image/png,image/jpeg,image/webp" aria-label="上传头像" @change="upload">
    <button type="button" :disabled="processing" @click="file?.click()">更换头像</button>
    <button v-if="fields.avatar" type="button" :disabled="processing" @click="fields.avatar=''">移除</button>
  </div>
  <p v-if="error" role="alert">{{ error }}</p>
  <div class="pair">
    <label>所在机构<input v-model.trim="fields.organization" maxlength="120"></label>
    <label>职称<input v-model.trim="fields.position" maxlength="60"></label>
    <label>联系邮箱<input type="email" v-model.trim="fields.email" autocomplete="off" maxlength="200"></label>
    <label>办公电话<input type="tel" v-model.trim="fields.phone" autocomplete="off" maxlength="40"></label>
  </div>
  <label class="checkbox-label"><input type="checkbox" v-model="fields.showContact">在主页展示邮箱和办公电话</label>
</template>
<style scoped>
.picture { display:flex; gap:16px; align-items:center; margin-top:20px; }
.picture :is(img,span) { width:86px; height:86px; border-radius:50%; object-fit:cover; display:grid; place-items:center; background:var(--ink); color:var(--paper); }
.picture input { display:none; }
button { color:var(--accent); background:none; border:0; padding:8px 0; }
.pair { display:grid; grid-template-columns:1fr 1fr; gap:0 24px; }
.pair input { margin-top:8px; }
[role=alert] { color:var(--error); }
@media(max-width:600px){.pair { grid-template-columns:1fr; }}
</style>
