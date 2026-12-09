<script setup lang="ts">
import { ref, watch } from 'vue'
import { Message } from '@arco-design/web-vue'
import { importWorkflowTemplate, type TemplatePreview } from '@/services/workflow'
const props = defineProps<{ visible: boolean }>()
const emit = defineEmits<{ 'update:visible': [boolean]; imported: [string] }>()
const content = ref('')
const name = ref('')
const callName = ref('')
const busy = ref(false)
const preview = ref<TemplatePreview | null>(null)
const acknowledged = ref(false)
watch([content, name, callName], () => {
  preview.value = null
  acknowledged.value = false
})
watch(
  () => props.visible,
  (value) => {
    if (value) {
      content.value = ''
      name.value = ''
      callName.value = ''
      preview.value = null
      acknowledged.value = false
    }
  },
)
async function readFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  preview.value = null
  content.value = ''
  if (file.size > 1_000_000) {
    Message.warning('模板文件不能超过 1MB')
    return
  }
  try {
    const text = await file.text()
    const data = JSON.parse(text)
    content.value = text
    name.value = typeof data?.workflow?.name === 'string' ? data.workflow.name : ''
    callName.value =
      typeof data?.workflow?.tool_call_name === 'string' ? data.workflow.tool_call_name : ''
  } catch {
    Message.error('请选择有效的 JSON 模板文件')
  }
}
async function submit(checkOnly: boolean) {
  busy.value = true
  try {
    const result = (
      await importWorkflowTemplate({
        content: content.value,
        name: name.value,
        tool_call_name: callName.value,
        preview: checkOnly,
      })
    ).data
    if (checkOnly) preview.value = result
    else if (result.id) {
      Message.success('已创建草稿，请重新绑定依赖并调试')
      emit('update:visible', false)
      emit('imported', result.id)
    }
  } catch {
    /* Request helper displays server validation errors. */
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <a-modal
    :visible="visible"
    title="导入工作流模板"
    :width="640"
    :mask-closable="false"
    :closable="!busy"
    @cancel="emit('update:visible', false)"
  >
    <a-alert class="mb-4"
      >支持本项目导出的 .llmops.json 模板。导入只创建草稿，不执行代码、不自动发布；不直接兼容 Dify
      DSL。</a-alert
    >
    <a-form :model="{}" layout="vertical" :disabled="busy">
      <a-form-item label="模板文件（最大 1MB）" required
        ><input type="file" accept=".json,application/json" :disabled="busy" @change="readFile"
      /></a-form-item>
      <a-form-item label="工作流名称" required
        ><a-input v-model="name" :max-length="50"
      /></a-form-item>
      <a-form-item label="英文调用名称" required
        ><a-input
          v-model="callName"
          :max-length="50"
          placeholder="字母或下划线开头，不与现有工作流重名"
      /></a-form-item>
    </a-form>
    <div v-if="preview" class="space-y-3">
      <a-alert type="success"
        >结构校验通过：{{ preview.node_count }} 个节点，{{ preview.edge_count }} 条连线。</a-alert
      >
      <ul class="text-sm text-gray-600 list-disc pl-5">
        <li v-for="warning in preview.warnings" :key="warning">{{ warning }}</li>
      </ul>
      <a-checkbox v-model="acknowledged" :disabled="busy"
        >我已了解依赖需重新绑定，将在运行前检查模板中的代码和请求地址。</a-checkbox
      >
    </div>
    <template #footer>
      <a-button :disabled="busy" @click="emit('update:visible', false)">取消</a-button>
      <a-button :loading="busy" :disabled="!content || !name || !callName" @click="submit(true)"
        >校验并预览</a-button
      >
      <a-button
        type="primary"
        :loading="busy"
        :disabled="!preview || !acknowledged"
        @click="submit(false)"
        >导入为新草稿</a-button
      >
    </template>
  </a-modal>
</template>
