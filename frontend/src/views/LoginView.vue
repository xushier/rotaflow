<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Lock, User } from '@element-plus/icons-vue'
import { useAppStore } from '@/stores/app'
import { useAuthStore } from '@/stores/auth'
import { errorMessage } from '@/api/http'

const route = useRoute()
const router = useRouter()
const app = useAppStore()
const auth = useAuthStore()

const username = ref('admin')
const password = ref('')
const errorText = ref('')
const loading = ref(false)

onMounted(() => {
  app.load()
})

async function submit() {
  if (loading.value) return
  if (!username.value.trim()) {
    errorText.value = '请输入账号'
    return
  }
  if (!password.value) {
    errorText.value = '请输入密码'
    return
  }
  loading.value = true
  errorText.value = ''
  try {
    await auth.login(username.value.trim(), password.value)
    ElMessage.success('登录成功')
    const redirect =
      typeof route.query.redirect === 'string' && route.query.redirect.startsWith('/')
        ? route.query.redirect
        : '/schedule'
    await router.replace(redirect)
  } catch (error) {
    errorText.value = errorMessage(error, '登录失败，请稍后重试')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <div class="login-card">
      <div class="brand">
        <img class="brand-logo" src="/logo.svg" alt="logo" />
        <div class="brand-text">
          <div class="brand-title">{{ app.name }}</div>
          <div class="brand-sub">{{ app.subtitle }}</div>
        </div>
      </div>

      <h1 class="login-title">登录管理后台</h1>
      <p class="login-desc">请使用管理员分配的账号登录，不同角色拥有不同操作权限。</p>

      <el-form @submit.prevent="submit">
        <el-input
          v-model="username"
          size="large"
          placeholder="账号"
          :prefix-icon="User"
          :disabled="loading"
          autocomplete="username"
          @keyup.enter="submit"
        />
        <el-input
          v-model="password"
          class="pwd-input"
          type="password"
          size="large"
          placeholder="密码"
          show-password
          :prefix-icon="Lock"
          :disabled="loading"
          autocomplete="current-password"
          @keyup.enter="submit"
        />
        <div v-if="errorText" class="login-error">{{ errorText }}</div>
        <el-button
          type="primary"
          size="large"
          class="login-btn"
          :loading="loading"
          native-type="submit"
          @click="submit"
        >
          登录
        </el-button>
      </el-form>

      <p class="login-foot">
        <template v-if="app.version">v{{ app.version }} · </template>
        {{ app.developer || '管理员' }} · 账号由管理员在“系统设置”中维护
      </p>
    </div>
  </div>
</template>

<style scoped>
.login-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
  background:
    radial-gradient(circle at 15% 0%, var(--brand-soft), transparent 55%),
    var(--bg);
}

.login-card {
  width: 100%;
  max-width: 384px;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 14px;
  box-shadow: 0 6px 24px rgba(16, 24, 40, 0.08);
  padding: 28px 28px 22px;
}

.brand {
  display: flex;
  align-items: center;
  gap: 11px;
}

.brand-logo {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  display: block;
}

.brand-title {
  font-size: 15.5px;
  font-weight: 600;
  letter-spacing: 0.2px;
}

.brand-sub {
  font-size: 11.5px;
  color: var(--text-faint);
  margin-top: 2px;
}

.login-title {
  margin: 26px 0 0;
  font-size: 20px;
  font-weight: 600;
  letter-spacing: 0.2px;
}

.login-desc {
  margin: 6px 0 18px;
  font-size: 12.5px;
  color: var(--text-muted);
  line-height: 1.6;
}

.pwd-input {
  margin-top: 12px;
}

.login-error {
  margin-top: 10px;
  font-size: 12.5px;
  color: #dc2626;
}

.login-btn {
  width: 100%;
  margin-top: 18px;
}

.login-foot {
  margin: 18px 0 0;
  font-size: 11.5px;
  color: var(--text-faint);
  text-align: center;
  line-height: 1.6;
}
</style>
