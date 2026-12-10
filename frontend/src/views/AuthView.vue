<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { auth, safeNext, signIn } from '../auth'

const route = useRoute(), router = useRouter()
const registration = computed(() => route.name === 'register')
const username = ref(''), password = ref(''), confirmation = ref('')
const busy = ref(false), error = ref('')
const next = computed(() => safeNext(route.query.next))
watch(() => route.name, () => { password.value = ''; confirmation.value = ''; error.value = '' })

async function submit() {
  error.value = ''
  if (registration.value && password.value !== confirmation.value) { error.value = '两次输入的密码不一致'; return }
  busy.value = true
  try {
    await signIn(username.value, password.value, registration.value)
    password.value = ''; confirmation.value = ''
    await router.replace(next.value)
  } catch (e) { error.value = (e as Error).message }
  finally { busy.value = false }
}
</script>

<template>
  <section class="auth-layout">
    <div class="auth-intro">
      <div class="eyebrow">Your academic space</div>
      <h1>{{ registration ? '建立你的学术连接。' : '欢迎回来。' }}</h1>
      <p>发现研究成果，了解研究者，在获得授权后维护自己的学者门户。</p>
      <RouterLink class="source-link" to="/">继续浏览公开成果</RouterLink>
    </div>
    <div class="auth-card">
      <h2>{{ registration ? '注册账号' : '登录账号' }}</h2>
      <p class="form-description">{{ registration ? '注册后将获得普通用户账号。门户维护权限须经认领审核。' : '使用你的用户名和密码登录。' }}</p>
      <p v-if="error || auth.error" role="alert" class="form-error">{{ error || auth.error }}</p>
      <form @submit.prevent="submit">
        <fieldset :disabled="busy">
          <label for="login-name">用户名</label>
          <input id="login-name" v-model="username" autocomplete="username" autocapitalize="none" spellcheck="false" required minlength="3" maxlength="40" pattern="[a-zA-Z][a-zA-Z0-9_.\-]*" aria-describedby="username-hint">
          <p id="username-hint" class="form-hint">3–40 个字符，字母开头，可含数字、点、下划线和连字符；不区分大小写。</p>
          <label for="password">密码</label>
          <input id="password" v-model="password" type="password" :autocomplete="registration ? 'new-password' : 'current-password'" required :minlength="registration ? 12 : 1" maxlength="128" :aria-describedby="registration ? 'password-hint' : undefined">
          <p v-if="registration" id="password-hint" class="form-hint">12–128 个字符，可以使用便于记忆的长密码。</p>
          <template v-if="registration">
            <label for="confirm-password">确认密码</label>
            <input id="confirm-password" v-model="confirmation" type="password" autocomplete="new-password" required minlength="12" maxlength="128">
          </template>
          <button class="primary form-submit" type="submit">{{ busy ? '正在提交…' : registration ? '注册并登录' : '登录' }}</button>
        </fieldset>
      </form>
      <p class="form-description">{{ registration ? '已有账号？' : '还没有账号？' }} <RouterLink class="source-link" :to="{ name: registration ? 'login' : 'register', query: { next } }">{{ registration ? '前往登录' : '创建账号' }}</RouterLink></p>
    </div>
  </section>
</template>
