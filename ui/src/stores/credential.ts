import { ref } from 'vue'
import { defineStore } from 'pinia'
import storage from '@/utils/storage'
import { setActiveWorkspace } from '@/utils/workspace'

// 定义基础授权凭证信息
const initCredential = {
  access_token: '',
  expire_at: 0,
}

export const useCredentialStore = defineStore('credential', () => {
  const credential = ref(storage.get('credential', initCredential))

  const update = (params: any) => {
    setActiveWorkspace('')
    credential.value = params
    storage.set('credential', params)
  }

  const clear = () => {
    setActiveWorkspace('')
    credential.value = initCredential
    storage.remove('credential')
  }

  return { credential, update, clear }
})
