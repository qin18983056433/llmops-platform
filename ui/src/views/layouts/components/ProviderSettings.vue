<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Message, Modal } from '@arco-design/web-vue'
import { apiPrefix } from '@/config'
import StoreIcon from '@/components/StoreIcon.vue'
import {
  getProviderConfigs,
  saveProviderConfig,
  testProviderConfig,
  deleteProviderConfig,
  type ProviderConfig,
  type ProviderInput,
  type Role,
} from '@/services/settings'

const providers = ref<ProviderConfig[]>([])
const role = ref<Role>('viewer')
const manager = computed(() => role.value === 'owner' || role.value === 'admin')
const loading = ref(false)
const visible = ref(false)
const selected = ref<ProviderConfig | null>(null)
const busy = ref(false)
const models = ref<string[]>([])
const form = ref<ProviderInput>({
  base_url: '',
  api_key: '',
  enabled: true,
  api_mode: 'auto',
  assistant_model: '',
  utility_model: '',
  embedding_model: '',
})
async function load() {
  loading.value = true
  try {
    const data = (await getProviderConfigs()).data
    providers.value = data.providers
    role.value = data.role
  } catch {
    /* Errors are shown by the request helper. */
  } finally {
    loading.value = false
  }
}
function edit(provider: ProviderConfig) {
  selected.value = provider
  form.value = {
    base_url: provider.base_url,
    api_key: '',
    enabled: provider.enabled,
    api_mode: provider.api_mode,
    assistant_model: provider.assistant_model,
    utility_model: provider.utility_model,
    embedding_model: '',
  }
  models.value = []
  visible.value = true
}
function payload() {
  return {
    ...form.value,
    assistant_model: form.value.assistant_model || '',
    utility_model: form.value.utility_model || '',
  }
}
async function test() {
  if (!selected.value) return
  busy.value = true
  try {
    models.value = (
      await testProviderConfig(selected.value.provider, payload())
    ).data.models.filter(Boolean)
    Message.success(`连接成功，可访问 ${models.value.length} 个模型`)
  } catch {
    /* Keep the entered values for correction. */
  } finally {
    busy.value = false
  }
}
async function save() {
  if (!selected.value) return
  busy.value = true
  try {
    await saveProviderConfig(selected.value.provider, payload())
    visible.value = false
    form.value.api_key = ''
    Message.success('供应商配置已保存，新请求立即生效')
    await load()
  } catch {
    /* Keep the modal open after validation failures. */
  } finally {
    busy.value = false
  }
}
function remove(provider: ProviderConfig) {
  Modal.confirm({
    title: '删除供应商配置',
    content: `删除 ${provider.label} 配置后，使用它的应用可能无法调用模型。`,
    onBeforeOk: async () => {
      try {
        await deleteProviderConfig(provider.provider)
        await load()
        return true
      } catch {
        return false
      }
    },
  })
}
onMounted(load)
</script>

<template>
  <div>
    <h2 class="text-xl font-bold text-gray-900 mb-2">模型供应商</h2>
    <p class="text-xs text-gray-500 mb-5">
      当前工作区共享配置。API Key 加密保存，页面不回显；仅所有者和管理员可修改。
    </p>
    <a-spin :loading="loading" class="block min-h-[240px]">
      <div class="grid grid-cols-1 md:grid-cols-2 gap-4">
        <a-card v-for="provider in providers" :key="provider.provider" class="rounded-xl">
          <div class="flex items-center gap-3 mb-3">
            <store-icon
              :src="`${apiPrefix}/language-models/${provider.provider}/icon`"
              :name="provider.label"
            />
            <div class="min-w-0">
              <div class="font-semibold">{{ provider.label }}</div>
              <div
                class="text-xs mt-1"
                :class="
                  provider.configured && provider.enabled && !provider.needs_reconfigure
                    ? 'text-green-600'
                    : 'text-gray-400'
                "
              >
                {{
                  provider.needs_reconfigure
                    ? '需重新配置密钥'
                    : provider.configured
                      ? provider.enabled
                        ? '已配置'
                        : '已停用'
                      : '未配置工作区密钥'
                }}
              </div>
            </div>
          </div>
          <p class="text-xs text-gray-500 truncate mb-4" :title="provider.base_url">
            {{ provider.base_url }}
          </p>
          <div v-if="manager" class="flex gap-2">
            <a-button size="small" type="primary" @click="edit(provider)">{{
              provider.configured ? '编辑配置' : '配置 API'
            }}</a-button><a-button
              v-if="provider.configured"
              size="small"
              status="danger"
              @click="remove(provider)"
              >删除</a-button
            >
          </div>
          <span v-else class="text-xs text-gray-400">仅管理员可配置</span>
        </a-card>
      </div>
    </a-spin>
    <a-modal
      :visible="visible"
      :title="`配置 ${selected?.label || ''}`"
      :width="600"
      :mask-closable="false"
      :closable="!busy"
      @cancel="
        () => {
          visible = false
          form.api_key = ''
        }
      "
    >
      <a-form :model="form" layout="vertical" :disabled="busy">
        <a-form-item label="API 基础地址" required
          ><a-input v-model="form.base_url" placeholder="https://api.example.com/v1" /><template
            #extra
            >OpenAI 兼容地址通常以 /v1 结尾；Ollama
            填写服务根地址。内网需管理员配置白名单。</template
          ></a-form-item
        >
        <a-form-item
          label="API Key"
          :required="selected?.provider !== 'ollama' && !selected?.api_key_configured"
          ><a-input-password
            v-model="form.api_key"
            :placeholder="
              selected?.api_key_configured ? '已保存，留空保留原密钥' : '填写供应商 API Key'
            "
        /></a-form-item>
        <a-form-item label="启用供应商"><a-switch v-model="form.enabled" /></a-form-item>
        <template v-if="selected?.provider === 'openai'">
          <a-form-item label="API 协议"
            ><a-select
              v-model="form.api_mode"
              :options="[
                { label: '自动选择', value: 'auto' },
                { label: 'Responses', value: 'responses' },
                { label: 'Chat Completions', value: 'chat_completions' },
              ]"
          /></a-form-item>
          <a-form-item label="辅助 Agent 模型"
            ><a-select
              v-model="form.assistant_model"
              allow-create
              allow-search
              allow-clear
              :options="models"
              placeholder="留空使用 gpt-6.1-terra，可先测试获取模型列表"
          /></a-form-item>
          <a-form-item label="摘要、标题等辅助任务模型"
            ><a-select
              v-model="form.utility_model"
              allow-create
              allow-search
              allow-clear
              :options="models"
              placeholder="留空使用 gpt-6-luna"
          /></a-form-item>
          <a-alert
            >聊天、辅助任务、图像、语音和 Embedding 会使用当前工作区的 OpenAI 配置。知识库维持
            text-embedding-3-small；更换后端后应确认向量兼容性并按需重建索引。</a-alert
          >
        </template>
      </a-form>
      <template #footer
        ><a-button
          :disabled="busy"
          @click="
            () => {
              visible = false
              form.api_key = ''
            }
          "
          >取消</a-button
        ><a-button :loading="busy" @click="test">测试连接</a-button
        ><a-button type="primary" :loading="busy" @click="save">保存</a-button></template
      >
    </a-modal>
  </div>
</template>
