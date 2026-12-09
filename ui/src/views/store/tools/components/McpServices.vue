<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Message, Modal } from '@arco-design/web-vue'
import StoreCard from '@/components/StoreCard.vue'
import { useWorkspaceStore } from '@/stores/workspace'
import StoreIcon from '@/components/StoreIcon.vue'
import {
  listMcpServers,
  saveMcpServer,
  testMcpServer,
  syncMcpServer,
  toggleMcpServer,
  deleteMcpServer,
  type McpConfig,
  type McpServer,
  type McpTool,
} from '@/services/mcp'

const workspace = useWorkspaceStore()
const servers = ref<McpServer[]>([])
const search = ref('')
const loading = ref(false)
const busyId = ref('')
const visible = ref(false)
const saving = ref(false)
const testing = ref(false)
const selected = ref<McpServer | null>(null)
const discovered = ref<McpTool[] | null>(null)
const keepHeaders = ref(true)
const headerJson = ref('{}')
const defaults = (): McpConfig => ({
  name: '',
  description: '',
  url: '',
  transport: 'streamable_http',
  timeout: 30,
  enabled: true,
  headers: {},
})
const form = ref<McpConfig>(defaults())
const filtered = computed(() =>
  servers.value.filter((s) =>
    `${s.name} ${s.description}`.toLowerCase().includes(search.value.toLowerCase()),
  ),
)

async function load() {
  loading.value = true
  try {
    servers.value = (await listMcpServers()).data
  } catch {
    /* Request helper displays the error. */
  } finally {
    loading.value = false
  }
}
function edit(server?: McpServer) {
  form.value = server
    ? {
        id: server.id,
        name: server.name,
        description: server.description,
        url: '',
        transport: server.transport,
        timeout: server.timeout,
        enabled: server.enabled,
        headers: null,
      }
    : defaults()
  headerJson.value = '{}'
  keepHeaders.value = !!server && !server.needs_reconfigure
  discovered.value = null
  visible.value = true
}
function payload(): McpConfig {
  if (!form.value.name.trim() || (!form.value.id && !form.value.url.trim())) {
    Message.warning('请填写服务名称和服务地址')
    throw new Error('Incomplete form')
  }
  let headers: Record<string, string> | null = null
  if (!form.value.id || !keepHeaders.value) {
    try {
      headers = JSON.parse(headerJson.value)
      if (
        !headers ||
        Array.isArray(headers) ||
        typeof headers !== 'object' ||
        Object.values(headers).some((v) => typeof v !== 'string')
      )
        throw new Error('Invalid headers')
    } catch {
      Message.warning('请求头必须是字符串键值组成的 JSON 对象')
      throw new Error('Invalid headers')
    }
  }
  return { ...form.value, name: form.value.name.trim(), url: form.value.url.trim(), headers }
}
async function test() {
  testing.value = true
  try {
    discovered.value = (await testMcpServer(payload())).data.tools
    Message.success(`连接成功，发现 ${discovered.value.length} 个工具`)
  } catch {
    /* Validation and request errors are displayed at source. */
  } finally {
    testing.value = false
  }
}
async function save() {
  saving.value = true
  try {
    await saveMcpServer(payload())
    visible.value = false
    headerJson.value = '{}'
    Message.success('服务已保存，工具已同步')
    await load()
  } catch {
    /* Keep the form open for correction. */
  } finally {
    saving.value = false
  }
}
async function sync(server: McpServer) {
  busyId.value = server.id
  try {
    const result = (await syncMcpServer(server.id)).data
    Message.success(`已同步 ${result.tool_count} 个工具`)
    await load()
  } catch {
    /* Keep the existing configuration after a failed sync. */
  } finally {
    busyId.value = ''
  }
}
async function toggle(server: McpServer, enabled: boolean) {
  busyId.value = server.id
  try {
    await toggleMcpServer(server.id, enabled)
    await load()
  } catch {
    /* Preserve the displayed state on failure. */
  } finally {
    busyId.value = ''
  }
}
function remove(server: McpServer) {
  Modal.confirm({
    title: '删除 MCP 服务',
    content: `删除「${server.name}」后，引用其工具的应用和工作流将无法继续调用。`,
    onBeforeOk: async () => {
      try {
        await deleteMcpServer(server.id)
        selected.value = null
        await load()
        return true
      } catch {
        return false
      }
    },
  })
}
onMounted(() => {
  if (workspace.canManage) load()
})
</script>

<template>
  <section>
    <a-alert v-if="!workspace.canManage"
      >MCP 连接和凭据仅限所有者及管理员管理。你可以在应用中使用已授权的工具。</a-alert
    >
    <template v-else>
      <div class="flex flex-wrap items-center justify-between gap-4 mb-5">
        <div>
          <div class="font-semibold text-gray-900">MCP 服务</div>
          <p class="text-xs text-gray-500 mt-1">
            连接远程服务，同步后可在应用或工作流的自定义插件列表中选用。
          </p>
        </div>
        <div class="flex gap-3">
          <a-input-search
            v-model="search"
            placeholder="搜索 MCP 服务"
            class="!w-[220px] rounded-lg"
          />
          <a-button type="primary" class="rounded-lg" @click="edit()"
            ><template #icon><icon-plus /></template>添加 MCP 服务</a-button
          >
        </div>
      </div>
      <a-spin :loading="loading" class="block min-h-[240px]">
        <a-row :gutter="[20, 20]">
          <a-col v-for="server in filtered" :key="server.id" :xs="24" :sm="12" :lg="8" :xl="6">
            <store-card
              :title="server.name"
              :subtitle="server.transport === 'sse' ? 'SSE' : 'Streamable HTTP'"
              :description="server.description || server.url"
              icon="/icons/mcp.svg"
              kind="tool"
              @select="selected = server"
            >
              <template #actions>
                <a-dropdown>
                  <a-button type="text" size="small" aria-label="MCP 服务操作" :disabled="!!busyId"
                    ><template #icon><icon-more /></template
                  ></a-button>
                  <template #content>
                    <a-doption @click="edit(server)">编辑服务</a-doption>
                    <a-doption @click="sync(server)">同步工具</a-doption>
                    <a-doption class="!text-red-600" @click="remove(server)">删除服务</a-doption>
                  </template>
                </a-dropdown>
              </template>
              <template #footer>
                <span class="inline-flex items-center gap-2" @click.stop>
                  <a-tooltip content="停用后，已有应用和工作流将无法调用该服务">
                    <a-switch
                      size="small"
                      :model-value="server.enabled"
                      :loading="busyId === server.id"
                      :disabled="!!busyId"
                      @change="(v) => toggle(server, Boolean(v))"
                    />
                  </a-tooltip>
                </span>
              </template>
            </store-card>
          </a-col>
        </a-row>
        <a-empty
          v-if="!loading && !filtered.length"
          description="暂无 MCP 服务，添加服务后即可发现工具"
          class="py-16"
        />
      </a-spin>
      <a-modal
        :visible="visible"
        :title="form.id ? '编辑 MCP 服务' : '添加 MCP 服务（HTTP）'"
        :width="640"
        :mask-closable="false"
        :closable="!saving && !testing"
        @cancel="
          () => {
            visible = false
            headerJson = '{}'
          }
        "
      >
        <a-form :model="form" layout="vertical" :disabled="saving || testing">
          <a-alert
            v-if="servers.find((s) => s.id === form.id)?.needs_reconfigure"
            type="warning"
            class="mb-4"
            >凭据无法解密，请重新填写完整地址和请求头后保存。</a-alert
          >
          <a-form-item label="服务名称" required
            ><a-input v-model="form.name" :max-length="30" placeholder="例如：团队知识库"
          /></a-form-item>
          <a-form-item label="服务地址" :required="!form.id">
            <a-input v-model="form.url" placeholder="https://example.com/mcp" />
            <template #extra>{{
              form.id
                ? '留空保留已保存的完整地址（包括查询参数）。填写新地址将替换原地址。'
                : '填写 MCP 端点地址，不是普通网页或 OpenAPI 地址。'
            }}</template>
          </a-form-item>
          <a-form-item label="传输协议">
            <a-radio-group v-model="form.transport"
              ><a-radio value="streamable_http">Streamable HTTP</a-radio
              ><a-radio value="sse">SSE（兼容旧服务）</a-radio></a-radio-group
            >
          </a-form-item>
          <a-form-item label="描述"
            ><a-textarea
              v-model="form.description"
              :max-length="1000"
              placeholder="服务用途与工具说明"
          /></a-form-item>
          <a-form-item label="连接与调用超时（秒）"
            ><a-input-number v-model="form.timeout" :min="5" :max="60" :precision="0"
          /></a-form-item>
          <a-form-item label="请求头（可选）">
            <div class="w-full">
              <a-checkbox v-if="form.id" v-model="keepHeaders" class="mb-2"
                >保留已保存的请求头</a-checkbox
              >
              <a-textarea
                v-if="!form.id || !keepHeaders"
                v-model="headerJson"
                :auto-size="{ minRows: 3, maxRows: 6 }"
                placeholder='{"Authorization":"Bearer YOUR_TOKEN"}'
              />
              <p class="text-xs text-gray-500 mt-1">
                鉴权信息加密保存，不会再次展示。请仅连接可信服务并授予最小权限；应用发布后，访问者也可能触发这些工具。内网地址需由部署管理员显式放行。
              </p>
            </div>
          </a-form-item>
          <a-alert v-if="discovered" type="success"
            >发现 {{ discovered.length }} 个工具：{{
              discovered.map((t) => t.name).join('、') || '当前服务没有工具'
            }}</a-alert
          >
        </a-form>
        <template #footer>
          <a-button
            :disabled="saving || testing"
            @click="
              () => {
                visible = false
                headerJson = '{}'
              }
            "
            >取消</a-button
          >
          <a-button :loading="testing" :disabled="saving" @click="test">测试连接</a-button>
          <a-button type="primary" :loading="saving" :disabled="testing" @click="save"
            >保存并同步工具</a-button
          >
        </template>
      </a-modal>
      <a-drawer
        :visible="!!selected"
        :width="480"
        :footer="false"
        title="MCP 服务详情"
        @cancel="selected = null"
      >
        <template v-if="selected">
          <div class="flex items-center gap-3 mb-4">
            <store-icon src="/icons/mcp.svg" :name="selected.name" kind="tool" />
            <div>
              <div class="font-semibold">{{ selected.name }}</div>
              <div class="text-xs text-gray-500">
                {{ selected.enabled ? '已启用' : '已停用' }} · {{ selected.tool_count }} 个工具
              </div>
            </div>
          </div>
          <p class="text-gray-500 mb-2 break-all">{{ selected.url }}</p>
          <p class="text-xs text-gray-400 mb-4">
            {{ selected.transport }} · {{ selected.timeout }} 秒超时 · 已配置请求头：{{
              selected.header_names.join('、') || '无'
            }}
          </p>
          <a-card v-for="tool in selected.tools" :key="tool.name" class="rounded-lg mb-3">
            <div class="font-semibold break-all">{{ tool.name }}</div>
            <p class="text-xs text-gray-500 mt-2 whitespace-pre-wrap break-words">
              {{ tool.description }}
            </p>
            <a-collapse class="mt-3" :bordered="false"
              ><a-collapse-item header="输入参数 JSON Schema" :key="tool.name">
                <pre class="text-xs whitespace-pre-wrap break-all">{{
                  JSON.stringify(tool.inputSchema, null, 2)
                }}</pre>
              </a-collapse-item></a-collapse
            >
          </a-card>
        </template>
      </a-drawer>
    </template>
  </section>
</template>
