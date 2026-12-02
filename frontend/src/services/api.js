const API_BASE = import.meta.env.VITE_API_URL || '/api/v1'

export function getStoredToken() {
  return localStorage.getItem('supportops_token')
}

export function setStoredToken(token) {
  if (token) {
    localStorage.setItem('supportops_token', token)
  } else {
    localStorage.removeItem('supportops_token')
  }
}

async function request(path, options = {}) {
  const token = getStoredToken()
  const headers = {
    'Content-Type': 'application/json',
    ...(options.headers || {}),
  }
  if (token) {
    headers.Authorization = `Bearer ${token}`
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  })

  const isJson = res.headers.get('content-type')?.includes('application/json')
  const data = isJson ? await res.json() : null

  if (!res.ok) {
    const message =
      data?.error?.message ||
      data?.detail ||
      `Request failed with status ${res.status}`
    const err = new Error(message)
    err.status = res.status
    err.code = data?.error?.code
    throw err
  }

  return data
}

export const api = {
  // Auth
  login: (payload) => request('/auth/login', { method: 'POST', body: JSON.stringify(payload) }),
  register: (payload) => request('/auth/register', { method: 'POST', body: JSON.stringify(payload) }),
  me: () => request('/auth/me'),

  // Categories
  listCategories: (includeInactive = false) =>
    request(`/categories?include_inactive=${includeInactive}`),
  createCategory: (payload) =>
    request('/categories', { method: 'POST', body: JSON.stringify(payload) }),
  updateCategory: (id, payload) =>
    request(`/categories/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),

  // Tickets
  listTickets: (params = {}) => {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '' && v !== false) {
        qs.set(k, String(v))
      }
    })
    return request(`/tickets?${qs.toString()}`)
  },
  createTicket: (payload) =>
    request('/tickets', { method: 'POST', body: JSON.stringify(payload) }),
  getTicketDetail: (id) => request(`/tickets/${id}`),
  updateTicket: (id, payload) =>
    request(`/tickets/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  assignTicket: (id, agentId) =>
    request(`/tickets/${id}/assign`, {
      method: 'POST',
      body: JSON.stringify({ agent_id: agentId || null }),
    }),
  postMessage: (id, payload) =>
    request(`/tickets/${id}/messages`, { method: 'POST', body: JSON.stringify(payload) }),
  listAgents: () => request('/tickets/agents'),

  // AI & HITL Approval
  getSuggestions: (ticketId) => request(`/tickets/${ticketId}/suggestions`),
  reprocessAI: (ticketId) => request(`/tickets/${ticketId}/reprocess-ai`, { method: 'POST' }),
  approveSuggestion: (ticketId, suggestionId, payload) =>
    request(`/tickets/${ticketId}/suggestions/${suggestionId}/approve`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  rejectSuggestion: (ticketId, suggestionId, payload) =>
    request(`/tickets/${ticketId}/suggestions/${suggestionId}/reject`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // Admin
  listUsers: (role) => request(`/admin/users${role ? `?role=${role}` : ''}`),
  createStaffUser: (payload) =>
    request('/admin/users', { method: 'POST', body: JSON.stringify(payload) }),
  updateUser: (id, payload) =>
    request(`/admin/users/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  getAnalytics: () => request('/admin/analytics'),
  getAIQueue: () => request('/admin/ai-queue'),
  getAuditLogs: (limit = 30) => request(`/admin/audit-logs?limit=${limit}`),
}
