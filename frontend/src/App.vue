<script setup lang="ts">
import { RouterLink, RouterView } from 'vue-router'
import './style.css'
</script>

<template>
  <header class="site-header">
    <RouterLink to="/" class="brand"><span class="brand-mark">A</span><span>AASP<small>学术成果分享平台</small></span></RouterLink>
    <nav aria-label="主导航"><RouterLink to="/">成果发现</RouterLink><RouterLink to="/overview">数据概览</RouterLink></nav>
    <span class="environment">本地开发 · 0.1</span>
  </header>
  <main><RouterView /></main>
  <footer>Academic Achievement Sharing Platform <span>公开元数据 · 来源可追溯</span></footer>
</template>
