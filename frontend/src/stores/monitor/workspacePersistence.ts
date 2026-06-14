import type { MonitorWorkspaceSnapshot } from '../../lib/workspaceApi'

const LOCAL_WORKSPACE_STORAGE_KEY = 'monitor-vue-workspace-v1'

export function readLocalWorkspaceSnapshot() {
  if (typeof window === 'undefined') return null

  try {
    const raw = window.localStorage.getItem(LOCAL_WORKSPACE_STORAGE_KEY)
    if (!raw) return null
    return JSON.parse(raw) as MonitorWorkspaceSnapshot
  } catch {
    return null
  }
}

export function persistLocalWorkspaceSnapshot(snapshot: MonitorWorkspaceSnapshot) {
  if (typeof window === 'undefined') return

  try {
    window.localStorage.setItem(LOCAL_WORKSPACE_STORAGE_KEY, JSON.stringify(snapshot))
  } catch {
    // Local persistence is a convenience fallback, never a blocking failure.
  }
}
