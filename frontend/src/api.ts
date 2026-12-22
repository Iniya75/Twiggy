// Token lives in sessionStorage: cleared with the tab, never put in a URL or log.
export const token = () => sessionStorage.getItem('tg')

export async function api<T = any>(path: string, body?: unknown, method = body ? 'POST' : 'GET'): Promise<T> {
  const res = await fetch('/api' + path, {
    method,
    headers: {
      'Content-Type': 'application/json',
      ...(token() && { Authorization: `Bearer ${token()}` }),
    },
    body: body ? JSON.stringify(body) : undefined,
  })
  if (res.status === 401 && token()) {
    sessionStorage.removeItem('tg')
    location.assign('/login')
  }
  const data = res.status === 204 ? null : await res.json().catch(() => null)
  if (!res.ok) throw new Error((typeof data?.detail === 'string' ? data.detail : data?.detail?.[0]?.msg) ?? `Request failed (${res.status})`)
  return data
}
