<script setup lang="ts">
import StoreIcon from './StoreIcon.vue'

withDefaults(defineProps<{
  title: string
  subtitle: string
  description: string
  icon?: string
  kind?: 'app' | 'tool'
  background?: string
}>(), { kind: 'app', background: '#eff6ff' })
defineEmits<{ select: [] }>()
</script>

<template>
  <a-card hoverable class="store-card" @click="$emit('select')">
    <div class="store-card-content">
      <div class="flex items-center gap-3 min-w-0">
        <store-icon :src="icon" :name="title" :kind="kind" :background="background" />
        <div class="flex-1 min-w-0">
          <div class="text-base font-semibold text-gray-900 truncate" :title="title">{{ title }}</div>
          <div class="text-xs text-gray-500 truncate mt-1" :title="subtitle">{{ subtitle }}</div>
        </div>
        <div v-if="$slots.actions" class="shrink-0" @click.stop><slot name="actions" /></div>
      </div>
      <div class="store-card-description" :title="description">{{ description }}</div>
      <div v-if="$slots.footer" class="store-card-footer"><slot name="footer" /></div>
    </div>
  </a-card>
</template>

<style scoped>
.store-card { height: 224px; width: 100%; border-radius: 12px; cursor: pointer; }
.store-card :deep(.arco-card-body) { height: 100%; box-sizing: border-box; padding: 20px; }
.store-card-content { display: flex; flex-direction: column; height: 100%; min-width: 0; gap: 16px; }
.store-card-description { color: #6b7280; font-size: 13px; line-height: 20px; height: 60px; flex-shrink: 0; overflow: hidden; display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 3; overflow-wrap: anywhere; }
.store-card-footer { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-top: auto; padding-top: 12px; border-top: 1px solid #f3f4f6; color: #9ca3af; font-size: 12px; line-height: 18px; }
</style>
