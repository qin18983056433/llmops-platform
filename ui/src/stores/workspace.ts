import { computed, ref } from 'vue'
import { defineStore } from 'pinia'
import { getWorkspaces, type Workspace } from '@/services/settings'
import { setActiveWorkspace } from '@/utils/workspace'

export const useWorkspaceStore = defineStore('workspace', () => {
  const workspaces = ref<Workspace[]>([])
  const selected = ref('')
  const actor = ref('')
  const current = computed(() => workspaces.value.find((w) => w.id === selected.value))
  const canManage = computed(() => ['owner', 'admin'].includes(current.value?.role || ''))
  async function load(accountId: string) {
    actor.value = accountId
    workspaces.value = (await getWorkspaces()).data
    const stored = localStorage.getItem(`llmops-workspace:${accountId}`)
    selected.value = workspaces.value.some((w) => w.id === stored) ? stored! : accountId
    setActiveWorkspace(selected.value)
  }
  function select(id: string) {
    if (!workspaces.value.some((w) => w.id === id)) return
    selected.value = id
    localStorage.setItem(`llmops-workspace:${actor.value}`, id)
    setActiveWorkspace(id)
  }
  return { workspaces, selected, current, canManage, load, select }
})
