import axios from 'axios'

/** 401 后的统一处理（登录接口本身除外），由 main.ts 注入，避免循环依赖 */
let unauthorizedHandler: (() => void) | null = null

export function setUnauthorizedHandler(handler: () => void) {
  unauthorizedHandler = handler
}

export const http = axios.create({
  timeout: 20000,
  withCredentials: true,
})

http.interceptors.response.use(
  (response) => response,
  (error) => {
    const status = error?.response?.status
    const url: string = error?.config?.url ?? ''
    if (status === 401 && !url.includes('/api/admin/login')) {
      unauthorizedHandler?.()
    }
    return Promise.reject(error)
  },
)

/** 提取后端 detail 文本，作为提示信息 */
export function errorMessage(error: any, fallback = '请求失败，请稍后重试'): string {
  const detail = error?.response?.data?.detail
  if (typeof detail === 'string' && detail) return detail
  if (Array.isArray(detail) && detail.length > 0) {
    return detail.map((item: any) => item?.msg ?? '').filter(Boolean).join('；') || fallback
  }
  if (error?.message) return error.message
  return fallback
}
