<script setup lang="ts">
import { RouterLink } from 'vue-router'
</script>
<template>
  <section class="account-panel access-denied"><h1>没有访问权限</h1><p>当前账号没有此页面的访问权限。可返回账号页查看角色，或继续浏览公开成果。</p><RouterLink to="/account" class="source-link">返回我的账号</RouterLink><RouterLink to="/" class="source-link">浏览公开成果</RouterLink></section>
</template>
