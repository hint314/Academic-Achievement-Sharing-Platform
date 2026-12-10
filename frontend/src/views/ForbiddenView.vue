<script setup lang="ts">
import { RouterLink } from 'vue-router'
</script>
<template>
  <section class="account-panel access-denied"><h1>没有访问权限</h1><p>当前账号没有访问此页面所需的权限。</p><RouterLink to="/account" class="source-link">返回我的账号</RouterLink></section>
</template>
