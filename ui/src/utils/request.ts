import { Message } from '@arco-design/web-vue'
import { apiPrefix, httpCode } from '@/config'
import { useCredentialStore } from '@/stores/credential'
import router from '@/router'
import { readEventStream } from './sse'
import { activeWorkspace } from './workspace'

const TIME_OUT = 100000

type FetchOptionType = Omit<RequestInit, 'body'> & {
  params?: Record<string, any>
  body?: BodyInit | Record<string, any> | null
}

function buildRequest(url: string, input: FetchOptionType = {}) {
  const { params, body, ...init } = input
  const headers = new Headers(init.headers)
  const token = useCredentialStore().credential.access_token
  if (token) headers.set('Authorization', `Bearer ${token}`)
  const workspace = activeWorkspace()
  if (workspace) headers.set('X-Workspace-Id', workspace)
  let requestBody: BodyInit | null | undefined
  if (body != null && typeof body === 'object' && !(body instanceof Blob) &&
      !(body instanceof FormData) && !(body instanceof URLSearchParams) &&
      !(body instanceof ArrayBuffer) && !ArrayBuffer.isView(body)) {
    headers.set('Content-Type', 'application/json')
    requestBody = JSON.stringify(body)
  } else {
    requestBody = body as BodyInit | null | undefined
  }
  let target = `${apiPrefix}${url.startsWith('/') ? url : `/${url}`}`
  if (params) {
    const query = new URLSearchParams()
    Object.entries(params).forEach(([key, value]) => {
      if (value != null) query.set(key, String(value))
    })
    if (query.size) target += `${target.includes('?') ? '&' : '?'}${query}`
  }
  return { target, options: { mode: 'cors', credentials: 'include', redirect: 'follow', ...init,
    headers, body: requestBody } as RequestInit }
}

async function parseJsonResponse(response: Response) {
  let data: any
  try {
    data = await response.json()
  } catch {
    throw new Error(`服务端未返回有效 JSON（HTTP ${response.status}）`)
  }
  if (data.code === httpCode.unauthorized) {
    useCredentialStore().clear()
    await router.replace({ name: 'auth-login' })
  } else if (data.code === httpCode.notFound) {
    await router.push({ name: 'errors-not-found' })
  } else if (data.code === httpCode.forbidden) {
    await router.push({ name: 'errors-forbidden' })
  }
  if (!response.ok || data.code !== httpCode.success) {
    throw new Error(data.message || `请求失败（HTTP ${response.status}）`)
  }
  return data
}

async function baseFetch<T>(url: string, options: FetchOptionType = {}): Promise<T> {
  const request = buildRequest(url, options)
  const controller = new AbortController()
  const abort = () => controller.abort()
  if (options.signal?.aborted) abort()
  options.signal?.addEventListener('abort', abort, { once: true })
  const timer = setTimeout(abort, TIME_OUT)
  try {
    const response = await fetch(request.target, { ...request.options, signal: controller.signal })
    return await parseJsonResponse(response)
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error)
    Message.error(controller.signal.aborted ? '请求已取消或超时' : message)
    throw error
  } finally {
    clearTimeout(timer)
    options.signal?.removeEventListener('abort', abort)
  }
}

export async function ssePost(
  url: string,
  options: FetchOptionType,
  onData: (data: Record<string, any>) => void,
) {
  const request = buildRequest(url, { ...options, method: 'POST' })
  try {
    const response = await fetch(request.target, request.options)
    const contentType = response.headers.get('Content-Type') || ''
    if (contentType.includes('application/json')) {
      await parseJsonResponse(response)
      throw new Error('服务端返回了 JSON，未返回预期的事件流')
    }
    if (!contentType.includes('text/event-stream')) {
      throw new Error(`服务端未返回事件流（HTTP ${response.status}）`)
    }
    await readEventStream(response, onData)
  } catch (error) {
    if (!options.signal?.aborted) Message.error(error instanceof Error ? error.message : '流式请求失败')
    throw error
  }
}

export const upload = <T>(url: string, options: any = {}): Promise<T> => {
  // 1 组装请求URL
  const urlWithPrefix = `${apiPrefix}${url.startsWith('/') ? url : `/${url}`}`

  // 2.组装xhr请求配置信息
  const defaultOptions = {
    method: 'POST',
    url: urlWithPrefix,
    headers: {},
    data: {},
  }
  options = {
    ...defaultOptions,
    ...options,
    headers: { ...defaultOptions.headers, ...options.headers },
  }
  const { credential, clear: clearCredential } = useCredentialStore()
  const access_token = credential.access_token
  if (access_token) options.headers['Authorization'] = `Bearer ${access_token}`
  const workspace = activeWorkspace()
  if (workspace) options.headers['X-Workspace-Id'] = workspace

  // 3.构建promise并使用xhr完成文件上传
  return new Promise((resolve, reject) => {
    // 4.创建xhr服务
    const xhr = new XMLHttpRequest()

    // 5.初始化xhr请求并配置headers
    xhr.open(options.method, options.url)
    for (const key in options.headers) {
      xhr.setRequestHeader(key, options.headers[key])
    }

    // 6.设置xhr响应格式并携带授权凭证（例如cookie）
    xhr.withCredentials = true
    xhr.responseType = 'json'
    xhr.timeout = TIME_OUT
    xhr.onerror = () => reject(new Error('上传网络错误'))
    xhr.ontimeout = () => reject(new Error('上传超时'))
    xhr.onabort = () => reject(new Error('上传已取消'))

    // 7.监听xhr状态变化并导出数据
    xhr.onreadystatechange = async () => {
      // 8.判断xhr的状态是不是为4，如果为4则代表已经传输完成（涵盖成功与失败）
      if (xhr.readyState === 4) {
        // 9.检查响应状态码，当HTTP状态码为200的时候表示请求成功
        if (xhr.status === 200) {
          // 10.判断业务状态码是否正常
          const response = xhr.response
          if (!response || typeof response !== 'object') {
            reject(new Error('上传接口未返回有效 JSON'))
            return
          }
          if (response.code === httpCode.success) {
            resolve(response)
          } else if (response.code === httpCode.unauthorized) {
            clearCredential()
            await router.replace({ path: '/auth/login' })
            reject(new Error(response.message || '登录已失效'))
          } else {
            reject(xhr.response)
          }
        } else {
          reject(xhr)
        }
      }
    }

    // 10.添加xhr进度监听
    xhr.upload.onprogress = options.onprogress

    // 11.发送请求
    xhr.send(options.data)
  })
}

export const request = <T>(url: string, options = {}) => {
  return baseFetch<T>(url, options)
}

export const get = <T>(url: string, options = {}) => {
  return request<T>(url, Object.assign({}, options, { method: 'GET' }))
}

export const post = <T>(url: string, options = {}) => {
  return request<T>(url, Object.assign({}, options, { method: 'POST' }))
}
