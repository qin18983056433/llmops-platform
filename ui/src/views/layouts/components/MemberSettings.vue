<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Message, Modal } from '@arco-design/web-vue'
import { useAccountStore } from '@/stores/account'
import { getMembers, changeMember, removeMember, type Member, type Role } from '@/services/settings'

const members = ref<Member[]>([])
const role = ref<Role>('viewer')
const loading = ref(false)
const busy = ref(false)
const visible = ref(false)
const email = ref('')
const desired = ref<Role>('viewer')
const account = useAccountStore()
const manager = computed(() => ['owner', 'admin'].includes(role.value))
const names: Record<Role, string> = {
  owner: '所有者',
  admin: '管理员',
  editor: '编辑者',
  viewer: '只读成员',
}
const options = computed(() =>
  (role.value === 'owner' ? ['admin', 'editor', 'viewer'] : ['editor', 'viewer']).map((value) => ({
    label: names[value as Role],
    value,
  })),
)
const editable = (member: Member) =>
  manager.value &&
  member.role !== 'owner' &&
  member.id !== account.account.id &&
  (role.value === 'owner' || member.role !== 'admin')
async function load() {
  loading.value = true
  try {
    const data = (await getMembers()).data
    members.value = data.members
    role.value = data.role
  } catch {
    /* Request errors are displayed by the helper. */
  } finally {
    loading.value = false
  }
}
async function invite() {
  if (!email.value.trim()) {
    Message.warning('请填写已注册用户的邮箱')
    return false
  }
  busy.value = true
  try {
    await changeMember(email.value.trim(), desired.value)
    Message.success('成员已加入当前工作区')
    visible.value = false
    email.value = ''
    await load()
    return true
  } catch {
    return false
  } finally {
    busy.value = false
  }
}
function change(member: Member, next: Role) {
  if (next === member.role) return
  Modal.confirm({
    title: '修改成员权限',
    content: `将 ${member.name || member.email} 的权限修改为「${names[next]}」？`,
    onBeforeOk: async () => {
      try {
        await changeMember(member.email, next)
        await load()
        return true
      } catch {
        return false
      }
    },
  })
}
function remove(member: Member) {
  Modal.confirm({
    title: '移除成员',
    content: `移除 ${member.name || member.email} 后，对方将无法继续访问当前工作区。`,
    onBeforeOk: async () => {
      try {
        await removeMember(member.email)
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
  <section>
    <div class="flex justify-between items-center mb-3">
      <h2 class="text-xl font-bold text-gray-900">成员管理</h2>
      <a-button
        v-if="manager"
        type="primary"
        @click="
          () => {
            visible = true
            desired = 'viewer'
            email = ''
          }
        "
        ><template #icon><icon-plus /></template>添加成员</a-button
      >
    </div>
    <p class="text-xs text-gray-500 mb-4">
      通过完整邮箱添加已注册用户，加入后可切换到此工作区协作，不会收到邀请邮件。
    </p>
    <a-alert class="mb-5"
      >管理员可配置模型与插件凭据、管理普通成员；编辑者可管理应用、知识库和工作流；只读成员可查看资源及运行已发布应用。只有所有者能授予管理员权限。</a-alert
    >
    <a-table :data="members" :loading="loading" :pagination="false" :bordered="false" row-key="id">
      <template #columns>
        <a-table-column title="成员"
          ><template #cell="{ record }"
            ><div class="flex gap-2 items-center">
              <a-avatar :size="32" :image-url="record.avatar">{{ record.name?.[0] }}</a-avatar>
              <div>
                <div>{{ record.name || '未设置昵称' }}</div>
                <div class="text-xs text-gray-500">{{ record.email }}</div>
              </div>
            </div></template
          ></a-table-column
        >
        <a-table-column title="角色" :width="130"
          ><template #cell="{ record }"
            ><a-select
              v-if="editable(record)"
              :model-value="record.role"
              :options="options"
              size="small"
              @change="(v) => change(record, v as Role)"
            /><span v-else>{{ names[record.role as Role] }}</span></template
          ></a-table-column
        >
        <a-table-column title="操作" :width="75"
          ><template #cell="{ record }"
            ><a-button
              v-if="editable(record)"
              type="text"
              status="danger"
              size="small"
              @click="remove(record)"
              >移除</a-button
            ><span v-else class="text-gray-400">—</span></template
          ></a-table-column
        >
      </template>
    </a-table>
    <a-modal
      :visible="visible"
      title="添加已注册成员"
      :ok-loading="busy"
      :mask-closable="false"
      @cancel="visible = false"
    >
      <a-form :model="{}" layout="vertical"
        ><a-form-item label="用户注册邮箱" required
          ><a-input v-model="email" placeholder="user@example.com" :max-length="255" /></a-form-item
        ><a-form-item label="工作区权限"
          ><a-select v-model="desired" :options="options" /></a-form-item
      ></a-form>
      <template #footer
        ><a-button :disabled="busy" @click="visible = false">取消</a-button
        ><a-button type="primary" :loading="busy" @click="invite">添加成员</a-button></template
      >
    </a-modal>
  </section>
</template>
