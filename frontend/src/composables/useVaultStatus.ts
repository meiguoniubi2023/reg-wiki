import { ref } from 'vue'
import { systemApi } from '../api'
import type { StatusInfo } from '../types/domain'

const status = ref<StatusInfo | null>(null)

export function useVaultStatus() {
  async function refreshStatus() {
    try {
      status.value = await systemApi.getStatus()
    } catch {
      // Backend may be restarting
    }
  }

  return {
    status,
    refreshStatus,
  }
}
