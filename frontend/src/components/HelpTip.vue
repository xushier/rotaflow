<script setup lang="ts">
import { QuestionFilled } from '@element-plus/icons-vue'

defineProps<{ text: string }>()
</script>

<template>
  <el-tooltip :content="text" placement="top" :show-after="80" popper-class="help-tooltip">
    <el-icon class="help-tip" tabindex="0" aria-label="说明">
      <QuestionFilled />
    </el-icon>
  </el-tooltip>
</template>
