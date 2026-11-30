<script setup>
import { useRouter } from 'vue-router'

const router = useRouter()
</script>

<template>
  <section class="exception" aria-labelledby="forbidden-title">
    <h1 id="forbidden-title" class="exception__title">无权访问此页面</h1>
    <p class="exception__desc">
      当前账号没有查看这个页面的权限，可以返回首页，或联系管理员调整权限。
    </p>
    <div class="exception__actions">
      <el-button type="primary" @click="router.push('/dashboard')">返回首页</el-button>
    </div>
  </section>
</template>