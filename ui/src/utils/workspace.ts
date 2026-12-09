export function activeWorkspace(): string {
  return typeof sessionStorage === 'undefined'
    ? ''
    : sessionStorage.getItem('llmops-active-workspace') || ''
}
export function setActiveWorkspace(value: string) {
  if (typeof sessionStorage !== 'undefined') {
    if (value) sessionStorage.setItem('llmops-active-workspace', value)
    else sessionStorage.removeItem('llmops-active-workspace')
  }
}
