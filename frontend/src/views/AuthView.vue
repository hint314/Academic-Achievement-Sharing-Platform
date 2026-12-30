<script setup lang="ts">
import { computed, nextTick, reactive, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { ApiError } from '../api'
import { safeNext, signIn } from '../auth'

const changed = window.history.state?.changed === true
const route = useRoute()
const router = useRouter()
const registration = computed(() => route.name === 'register')
const destination = computed(() => {
  const path = safeNext(route.query.next)
  const target = router.resolve(path)
  return target.matched.length && !['login', 'register'].includes(String(target.name)) ? path : '/account'
})
const fields = reactive({ username: '', password: '', confirmation: '' })
type Field = keyof typeof fields
const touched = reactive({ username: false, password: false, confirmation: false })
const visible = reactive({ password: false, confirmation: false })
const busy = ref(false)
const error = ref('')
const taken = ref('')
const form = ref<HTMLFormElement>()
const secrets = computed(() => registration.value ? ['password', 'confirmation'] as const : ['password'] as const)

function message(field: Field) {
  if (!touched[field]) return ''
  const name = fields.username.trim()
  if (field === 'username') {
    if (!name) return '请输入用户名'
    if (name.length < 3 || name.length > 40) return '用户名长度为 3 至 40 个字符'
    if (!/^[a-z]/i.test(name)) return '用户名需要以英文字母开头'
    if (!/^[a-z0-9_.-]+$/i.test(name)) return '只能使用英文字母、数字、点、下划线和连字符'
    return taken.value
  }
  if (field === 'password') {
    if (!fields.password) return '请输入密码'
    const length = Array.from(fields.password).length
    if (registration.value && length < 12) return '密码至少需要 12 个字符'
    if (length > 128) return '密码最多 128 个字符'
    return ''
  }
  if (!fields.confirmation) return '请再次输入密码'
  return fields.confirmation === fields.password ? '' : '两次输入的密码不一致'
}

watch(registration, () => {
  fields.password = fields.confirmation = ''
  visible.password = visible.confirmation = false
  touched.username = touched.password = touched.confirmation = false
  taken.value = error.value = ''
})

async function submit() {
  if (busy.value) return
  error.value = ''
  const order: Field[] = ['username', ...secrets.value]
  order.forEach(key => { touched[key] = true })
  const invalid = order.find(key => message(key))
  if (invalid) {
    await nextTick()
    form.value?.querySelector<HTMLInputElement>('#' + invalid)?.focus()
    return
  }
  busy.value = true
  visible.password = visible.confirmation = false
  const target = destination.value
  try {
    await signIn(fields.username.trim(), fields.password, registration.value)
    fields.password = fields.confirmation = ''
    await router.replace(target)
  } catch (e) {
    if (registration.value && e instanceof ApiError && (e.status === 409 || e.status === 422)) {
      taken.value = e.message
    } else if (e instanceof ApiError && e.status === 401) {
      error.value = '用户名或密码错误，或账号不可用'
    } else if (e instanceof ApiError && e.status === 429) {
      error.value = '操作过于频繁，请稍后再试'
    } else {
      error.value = '暂时无法连接账号服务，请稍后重试'
    }
  } finally {
    busy.value = false
    if (taken.value || error.value) {
      await nextTick()
      form.value?.querySelector<HTMLInputElement>(taken.value ? '#username' : '#password')?.select()
    }
  }
}
</script>

<template>
  <section class="auth-page">
    <div class="fresco-panel" aria-hidden="true"></div>
    <form ref="form" :key="route.name" novalidate @submit.prevent="submit" @input="error = ''">
      <h1>{{ registration ? '创建账号' : '登录知源' }}</h1>
      <p v-if="changed && !registration" role="status">密码已修改，所有设备已退出。请使用新密码登录。</p>
      <fieldset :disabled="busy">
        <label for="username">用户名</label>
        <input id="username" v-model="fields.username" name="username" required autocomplete="username" minlength="3" maxlength="40"
          autocapitalize="none" spellcheck="false" :placeholder="registration ? '英文字母开头，3 至 40 个字符' : '输入用户名'"
          :aria-invalid="!!message('username')" :aria-describedby="message('username') ? 'username-error' : undefined"
          @input="taken = ''">
        <p v-if="message('username')" id="username-error" role="alert">{{ message('username') }}</p>
        <template v-for="key in secrets" :key="key">
          <label :for="key">{{ key === 'password' ? '密码' : '确认密码' }}</label>
          <div class="secret">
            <input :id="key" v-model="fields[key]" :name="key" :type="visible[key] ? 'text' : 'password'"
              :minlength="registration ? 12 : 1" :autocomplete="registration ? 'new-password' : 'current-password'" required
              autocapitalize="none" spellcheck="false"
              :placeholder="key === 'confirmation' ? '再次输入密码' : registration ? '至少 12 个字符' : '输入密码'"
              :aria-invalid="!!message(key)" :aria-describedby="message(key) ? key + '-error' : key === 'password' && error ? 'auth-error' : undefined"
              @focus="touched[key === 'confirmation' ? 'password' : 'username'] = true">
            <button type="button" :aria-controls="key"
              :aria-label="(visible[key] ? '隐藏' : '显示') + (key === 'password' ? '密码' : '确认密码')"
              @click="visible[key] = !visible[key]">
              <svg viewBox="0 0 24 24" width="21" height="21" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true">
                <path d="M2 12Q12-3 22 12Q12 27 2 12Z"/><circle cx="12" cy="12" r="3.2"/>
                <path v-if="visible[key]" d="M3 3 21 21"/>
              </svg>
            </button>
          </div>
          <p v-if="message(key)" :id="key + '-error'" role="alert">{{ message(key) }}</p>
        </template>
        <p v-if="error" id="auth-error" role="alert">{{ error }}</p>
        <button type="submit" class="submit">
          {{ busy ? (registration ? '正在创建账号…' : '正在登录…') : registration ? '注册并登录' : '登录' }}
        </button>
      </fieldset>
      <div class="switch">
        {{ registration ? '已有账号？' : '还没有账号？' }}
        <RouterLink :to="{ name: registration ? 'login' : 'register', query: route.query.next ? { next: destination } : {} }"
          :aria-disabled="busy" @click.capture="busy && $event.preventDefault()">{{ registration ? '前往登录' : '创建账号' }}</RouterLink>
      </div>
    </form>
  </section>
</template>

<style scoped>
.auth-page { display:grid; grid-template-columns: minmax(420px,45%) 1fr; min-height:calc(100svh - 82px); }
.fresco-panel { grid-area:1 / 2; position:relative; background:var(--ink) url('../assets/academy-fresco.png') center / cover; }
.fresco-panel::after { content:''; position:absolute; inset:24px; border:1px solid rgb(243 240 230 / 45%); }
form { width:min(76%,398px); margin:auto; padding:54px 0 72px; }
h1 { font:600 clamp(34px,3.2vw,46px)/1.3 'Songti SC',SimSun,serif; letter-spacing:.05em; margin:0 0 34px; }
label { margin:22px 0 8px; font-weight:500; }
label:first-child { margin-top:0; }
input { height:52px; border:1px solid #aaa797; border-radius:0; background:transparent; color:var(--ink); padding:0 15px; }
input::placeholder { color:var(--muted); font-size:15px; }
input:focus { outline:1px solid var(--ink); outline-offset:0; border-color:var(--ink); }
input[aria-invalid=true] { border-color:var(--error); }
.secret { position:relative; }
.secret input { padding-right:54px; }
.secret button { position:absolute; right:1px; top:1px; width:50px; height:50px; display:grid; place-items:center; color:var(--muted); background:transparent; border:0; }
.secret button:hover { color:var(--ink); }
[role=alert] { margin:8px 0 0; color:var(--error); font-size:15px; }
.submit { display:block; margin-top:32px; width:100%; min-height:52px; border:0; background:var(--ink); color:var(--paper); font-weight:600; letter-spacing:.08em; }
.submit:hover:not(:disabled) { background:var(--accent); }
.switch { margin-top:24px; text-align:center; font-size:15px; color:var(--muted); }
.switch a { color:var(--accent); text-decoration:underline; text-underline-offset:5px; padding:8px 0; }
@media(max-width:760px) {
  .auth-page { display:block; min-height:0; }
  .fresco-panel { height:clamp(84px,14svh,128px); background-position:center 53%; }
  .fresco-panel::after { inset:10px; }
  form { width:min(86%,410px); padding:24px 0; }
  h1 { margin-bottom:22px; font-size:32px; }
  label { margin:16px 0 6px; }
  .submit { margin-top:20px; }
  .switch { margin-top:18px; }
}
@media(max-height:660px) and (max-width:760px) { .fresco-panel { display:none; } }
</style>
