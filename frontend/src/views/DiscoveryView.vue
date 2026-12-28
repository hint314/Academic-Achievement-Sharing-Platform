<script setup lang="ts">
import { useRoute } from 'vue-router'
import FieldSearch from '../components/FieldSearch.vue'
import SearchView from './SearchView.vue'
const route = useRoute()
</script>

<template>
  <FieldSearch v-if="route.query.include_secondary === 'true'" />
  <SearchView v-else />
</template>
