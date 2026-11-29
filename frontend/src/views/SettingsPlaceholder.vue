<script setup>
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import PageHeader from '../components/PageHeader.vue'
import EmptyState from '../components/EmptyState.vue'

const route = useRoute()
const title = computed(() => route.meta?.title ?? '设置')
</script>

<template>
  <div class="placeholder">
    <PageHeader
      :title="title"
      description="该功能现在还不能使用。"
      :breadcrumb="['设置', title]"
    />
    <div class="placeholder__panel panel">
      <EmptyState title="功能建设中" />
    </div>
  </div>
</template>

<style scoped>
.placeholder__panel {
  padding: 20px;
}
</style>