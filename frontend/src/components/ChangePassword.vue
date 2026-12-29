<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { ApiError, write } from '../api'
import { auth, clearIdentity } from '../auth'

const router = useRouter()
const dialog = ref<HTMLDialogElement>()
const current = ref(''), next = ref(''), confirmation = ref('')
const busy = ref(false), error = ref('')
function reset() {
  current.value = next.value = confirmation.value = error.value = ''
}

async function submit() {
  if (busy.value || !auth.session) return
  const length = Array.from(next.value).length
  if (length < 12 || length > 128) {
    error.value = '新密码长度应为 12 至 128 个字符'
    return
  }
  if (next.value === current.value) {
    error.value = '新密码不能与当前密码相同'
    return
  }
  if (confirmation.value !== next.value) {
    error.value = '两次输入的新密码不一致'
    return
  }
  busy.value = true
  let changed = false
  try {
    await write('/auth/password', {
      current_password: current.value, new_password: next.value,
    }, auth.session.csrf_token)
    changed = true
  } catch (e) {
    if (!(e instanceof ApiError && e.status === 401)) {
      error.value = e instanceof ApiError && e.status < 500
        ? e.message : '未能确认修改结果，请重新登录后确认密码是否已更新'
      return
    }
  } finally {
    busy.value = false
  }
  dialog.value?.close()
  reset()
  clearIdentity()
  await router.replace({ name: 'login', query: { next: '/account' }, state: { changed } })
}
</script>

<template>
  <button type="button" class="change" aria-haspopup="dialog" @click="dialog?.showModal()">修改密码</button>
  <dialog ref="dialog" aria-labelledby="password-title" @close="reset" @cancel="busy && $event.preventDefault()">
    <form @submit.prevent="submit" @input="error = ''">
      <h2 id="password-title">修改密码</h2>
      <p>修改后所有设备都会退出登录，请使用新密码重新登录。</p>
      <input type="text" hidden autocomplete="username" :value="auth.session?.account.login_name">
      <label>当前密码<input v-model="current" type="password" required autofocus autocomplete="current-password"></label>
      <label>新密码<input v-model="next" type="password" required autocomplete="new-password" placeholder="12 至 128 个字符"></label>
      <label>确认新密码<input v-model="confirmation" type="password" required autocomplete="new-password"></label>
      <p v-if="error" role="alert">{{ error }}</p>
      <footer>
        <button type="button" :disabled="busy" @click="dialog?.close()">取消</button>
        <button type="submit" :disabled="busy">{{ busy ? '正在保存…' : '确认修改' }}</button>
      </footer>
    </form>
  </dialog>
</template>

<style scoped>
.change { color:var(--accent); border:0; background:none; padding:14px 0; }
.change:hover { text-decoration:underline; }
dialog { width:min(440px,92vw); padding:clamp(20px,5vw,32px); color:var(--ink); background:var(--paper); border:1px solid var(--line); }
dialog::backdrop { background:rgb(18 28 25 / 55%); }
h2 { margin:0; font:600 26px 'Songti SC',serif; }
p { margin:10px 0 18px; font-size:14px; color:var(--muted); }
label { display:block; margin-top:14px; }
input[type=password] { display:block; width:100%; padding:10px; margin-top:5px; border:1px solid var(--line); background:white; color:var(--ink); }
[role=alert] { color:var(--error); }
footer { margin-top:24px; display:flex; justify-content:flex-end; gap:12px; }
footer button { padding:9px 18px; background:none; color:inherit; border:1px solid var(--line); }
button[type=submit] { background:var(--ink); color:var(--paper); border-color:var(--ink); }
</style>
