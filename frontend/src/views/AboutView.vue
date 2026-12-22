<script setup lang="ts">
import { onMounted } from 'vue'
import { useAppStore } from '@/stores/app'

const app = useAppStore()

onMounted(() => {
  app.load()
})
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <h1>关于</h1>
        <p>版本信息、开发者与更新日志。版本号统一来源于服务端，发布新版本时同步更新。</p>
      </div>
    </div>

    <div class="panel card hero">
      <img class="hero-logo" src="/logo.svg" alt="logo" />
      <div class="hero-main">
        <div class="hero-title">
          <h2>{{ app.name }}</h2>
          <el-tag effect="dark" size="small" round>v{{ app.version || '—' }}</el-tag>
        </div>
        <p class="hero-sub">{{ app.subtitle }}</p>
        <p class="hero-meta">
          开发者：<b>{{ app.developer || '—' }}</b>
        </p>
      </div>
    </div>

    <div class="about-grid">
      <div class="panel card info-card">
        <div class="card-head">
          <h3>版本信息</h3>
        </div>
        <div class="info-list">
          <div class="info-row">
            <span>当前版本</span>
            <b>v{{ app.version || '—' }}</b>
          </div>
          <div class="info-row">
            <span>开发者</span>
            <b>{{ app.developer || '—' }}</b>
          </div>
          <div class="info-row">
            <span>管理后台</span>
            <b>Vue 3 · Element Plus</b>
          </div>
          <div class="info-row">
            <span>服务端</span>
            <b>FastAPI · SQLite</b>
          </div>
        </div>
      </div>

      <div class="panel card info-card">
        <div class="card-head">
          <h3>版本维护</h3>
        </div>
        <p class="tip-text">
          发布新版本时，需要同时更新版本号与更新日志，确保关于页、侧边栏、
          登录页展示一致的版本信息。
        </p>
        <p class="tip-path">版本号唯一来源：app/version.py · frontend/package.json</p>
      </div>
    </div>

    <div class="panel card changelog">
      <div class="card-head">
        <h3>更新日志</h3>
        <span class="faint">共 {{ app.changelog.length }} 个版本</span>
      </div>
      <el-timeline class="timeline">
        <el-timeline-item
          v-for="(entry, index) in app.changelog"
          :key="entry.version"
          :timestamp="entry.date"
          placement="top"
          :type="index === 0 ? 'primary' : ''"
        >
          <div class="log-head">
            <b>v{{ entry.version }}</b>
            <el-tag v-if="index === 0" size="small" type="success" effect="plain">
              最新
            </el-tag>
          </div>
          <ul class="log-list">
            <li v-for="item in entry.items" :key="item">{{ item }}</li>
          </ul>
        </el-timeline-item>
      </el-timeline>
    </div>
  </div>
</template>

<style scoped>
.hero {
  display: flex;
  align-items: center;
  gap: 20px;
  padding: 26px 28px;
  margin-bottom: 16px;
  background:
    radial-gradient(circle at 0% 0%, var(--brand-soft), transparent 60%),
    var(--card);
}

.hero-logo {
  width: 68px;
  height: 68px;
  border-radius: 18px;
  flex-shrink: 0;
  box-shadow: 0 8px 22px rgba(37, 99, 235, 0.22);
}

.hero-main {
  min-width: 0;
}

.hero-title {
  display: flex;
  align-items: center;
  gap: 10px;
}

.hero-title h2 {
  margin: 0;
  font-size: 21px;
  font-weight: 650;
  letter-spacing: 0.2px;
}

.hero-sub {
  margin: 5px 0 0;
  font-size: 13px;
  color: var(--text-muted);
}

.hero-meta {
  margin: 10px 0 0;
  font-size: 12.5px;
  color: var(--text-faint);
}

.hero-meta b {
  color: var(--text);
  font-weight: 500;
}

.about-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 16px;
  margin-bottom: 16px;
}

.info-card {
  padding: 18px 20px;
}

.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 14px;
}

.card-head h3 {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
}

.info-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.info-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-size: 12.5px;
  color: var(--text-muted);
}

.info-row b {
  color: var(--text);
  font-weight: 500;
}

.tip-text {
  margin: 0 0 10px;
  font-size: 12.5px;
  color: var(--text-muted);
  line-height: 1.7;
}

.tip-path {
  margin: 0;
  padding: 8px 10px;
  border-radius: 6px;
  background: var(--soft-bg);
  font-size: 11.5px;
  color: var(--text-faint);
}

.changelog {
  padding: 18px 20px 8px;
}

.timeline {
  padding-left: 2px;
}

.log-head {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13.5px;
}

.log-list {
  margin: 8px 0 0;
  padding-left: 18px;
  font-size: 12.5px;
  color: var(--text-muted);
  line-height: 1.8;
}

@media (max-width: 767px) {
  .hero {
    padding: 20px;
    gap: 14px;
  }

  .hero-logo {
    width: 54px;
    height: 54px;
    border-radius: 14px;
  }

  .hero-title h2 {
    font-size: 18px;
  }

  .about-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>
