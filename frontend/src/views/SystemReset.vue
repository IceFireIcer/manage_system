<script setup>
import { computed, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useRouter } from 'vue-router'
import api from '../api'
import PageHeader from '../components/PageHeader.vue'
import EmptyState from '../components/EmptyState.vue'
import { useUserStore } from '../stores/user'

const router = useRouter()
const userStore = useUserStore()

const isSuper = computed(
  () => (userStore.activeRole ?? userStore.user?.role) === 'super_admin',
)

const form = reactive({
  adminAccount: userStore.user?.account ?? '',
  adminName: userStore.user?.name ?? '',
  password: '',
  confirmPassword: '',
  confirmText: '',
})

const submitting = ref(false)
const error = ref('')

function validate() {
  if (!form.adminAccount.trim()) return '请输入新管理员账号'
  if (!form.adminName.trim()) return '请输入管理员姓名'
  if (form.password.length < 8) return '新密码至少 8 位'
  if (form.password !== form.confirmPassword) return '两次输入的密码不一致'
  if (form.confirmText.trim() !== '重置系统') return '请输入「重置系统」确认'
  return ''
}

async function submit() {
  if (submitting.value) return
  error.value = validate()
  if (error.value) return

  try {
    await ElMessageBox.confirm(
      '重置后，系统中的耗材、领用、课程、账号、日志和配置都会清空，且无法恢复。确认继续？',
      '确认重置系统',
      {
        type: 'warning',
        confirmButtonText: '继续重置',
        cancelButtonText: '取消',
      },
    )
  } catch {
    return
  }

  submitting.value = true
  error.value = ''
  try {
    const { data } = await api.post('/settings/system/reset', {
      admin_account: form.adminAccount.trim(),
      admin_name: form.adminName.trim(),
      admin_password: form.password,
      confirm_text: form.confirmText.trim(),
    })
    await ElMessageBox.alert(
      `新管理员账号：${data.admin_account}\n请使用刚设置的密码登录。登录后会要求修改密码，并重新完成系统初始化。`,
      '系统已重置',
      { type: 'success', confirmButtonText: '去登录' },
    )
    userStore.clearUser()
    await router.replace('/login')
  } catch (err) {
    error.value = err.response?.data?.detail || '重置失败，请稍后重试'
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="system-reset">
    <PageHeader
      title="重置系统"
      description="清除系统内的全部数据，并重新进入初始化流程。此操作不可撤销。"
      :breadcrumb="['设置', '重置系统']"
    />

    <section class="panel system-reset__panel">
      <EmptyState
        v-if="!isSuper"
        title="只有超级管理员可以重置系统"
        description="请使用超级管理员账号操作。"
      />

      <template v-else>
        <el-alert
          type="error"
          :closable="false"
          show-icon
          title="重置后所有数据都会被删除"
          description="包括耗材、领用记录、课程、账号、日志、AI 配置和系统参数。当前登录会立即失效。"
        />

        <el-form label-position="top" class="system-reset__form" @submit.prevent>
          <el-form-item label="新管理员账号">
            <el-input v-model="form.adminAccount" maxlength="64" autocomplete="off" />
          </el-form-item>
          <el-form-item label="管理员姓名">
            <el-input v-model="form.adminName" maxlength="64" />
          </el-form-item>
          <el-form-item label="新密码">
            <el-input
              v-model="form.password"
              type="password"
              show-password
              maxlength="64"
              autocomplete="new-password"
            />
          </el-form-item>
          <el-form-item label="确认新密码">
            <el-input
              v-model="form.confirmPassword"
              type="password"
              show-password
              maxlength="64"
              autocomplete="new-password"
            />
          </el-form-item>
          <el-form-item label="确认文字">
            <el-input v-model="form.confirmText" maxlength="16" placeholder="请输入「重置系统」" />
          </el-form-item>
        </el-form>

        <p v-if="error" class="system-reset__error" role="alert">{{ error }}</p>

        <p class="system-reset__hint">
          新密码至少 8 位。重置完成后请使用新账号登录，系统会要求修改密码并重新完成初始化。
        </p>

        <div class="system-reset__actions">
          <el-button type="danger" :loading="submitting" @click="submit">重置系统</el-button>
        </div>
      </template>
    </section>
  </div>
</template>

<style scoped>
.system-reset {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.system-reset__panel {
  max-width: 640px;
  padding: 24px;
}

.system-reset__form {
  max-width: 460px;
  margin-top: 20px;
}

.system-reset__error {
  margin: 12px 0 0;
  color: var(--danger);
  font-size: 13px;
  line-height: 20px;
}

.system-reset__hint {
  margin: 12px 0 0;
  color: var(--text-muted);
  font-size: 12px;
  line-height: 18px;
}

.system-reset__actions {
  margin-top: 20px;
}
</style>