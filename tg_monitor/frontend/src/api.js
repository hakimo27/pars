import { auth } from './auth.js'

const BASE = '/api'

async function req(path, opts = {}) {
  const token = auth.getToken()
  const isForm = opts.body instanceof FormData
  const headers = {
    ...(isForm ? {} : (opts.body ? { 'Content-Type': 'application/json' } : {})),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(opts.headers || {}),
  }
  const r = await fetch(BASE + path, { ...opts, headers })
  if (r.status === 401) {
    auth.clear()
    if (location.pathname !== '/login') location.href = '/login'
    throw new Error('unauthorized')
  }
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`
    try { const j = await r.json(); if (j.detail) msg = j.detail } catch {}
    throw new Error(msg)
  }
  const ct = r.headers.get('content-type') || ''
  return ct.includes('application/json') ? r.json() : r.text()
}

const qs = (params) =>
  new URLSearchParams(Object.entries(params || {}).filter(([, v]) => v !== undefined && v !== null && v !== '')).toString()

export const api = {
  login: async (username, password) => {
    const fd = new FormData()
    fd.append('username', username)
    fd.append('password', password)
    const r = await fetch(BASE + '/auth/login', { method: 'POST', body: fd })
    if (!r.ok) {
      let msg = `${r.status}`
      try { const j = await r.json(); if (j.detail) msg = j.detail } catch {}
      throw new Error(msg)
    }
    return r.json()
  },
  me: () => req('/auth/me'),
  changePassword: (old_password, new_password) => req('/auth/change_password', { method: 'POST', body: JSON.stringify({ old_password, new_password }) }),
  users: () => req('/auth/users'),
  userAdd: (body) => req('/auth/users', { method: 'POST', body: JSON.stringify(body) }),
  userDelete: (id) => req(`/auth/users/${id}`, { method: 'DELETE' }),

  stats: () => req('/stats'),
  messages: (p = {}) => req('/messages' + (qs(p) ? '?' + qs(p) : '')),
  exportCsvUrl: (p = {}) => BASE + '/messages/export.csv' + (qs(p) ? '?' + qs(p) : ''),

  groups: (p = {}) => req('/groups' + (qs(p) ? '?' + qs(p) : '')),
  groupTags: () => req('/groups/tags'),
  groupPatch: (chat_id, body) => req(`/groups/${chat_id}`, { method: 'PATCH', body: JSON.stringify(body) }),

  keywords: () => req('/keywords'),
  keywordAdd: (body) => req('/keywords', { method: 'POST', body: JSON.stringify(body) }),
  keywordPatch: (id, body) => req(`/keywords/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  keywordDel: (id) => req(`/keywords/${id}`, { method: 'DELETE' }),
  keywordsBulkPatch: (body) => req('/keywords/bulk', { method: 'PATCH', body: JSON.stringify(body) }),
  keywordsBulkDelete: (ids) => req('/keywords/bulk', { method: 'DELETE', body: JSON.stringify({ ids }) }),
  keywordTest: (body) => req('/keywords/_test', { method: 'POST', body: JSON.stringify(body) }),

  accounts: () => req('/accounts'),
  accountGroups: (id) => req(`/accounts/${id}/groups`),
  accountPatch: (id, body) => req(`/accounts/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  accountDelete: (id) => req(`/accounts/${id}`, { method: 'DELETE' }),
  accountSync: (id) => req(`/accounts/${id}/sync_dialogs`, { method: 'POST' }),
  accountClearOrchestratorState: (id) => req(`/accounts/${id}/orchestrator/clear_state`, { method: 'POST' }),
  accountsSyncAll: () => req('/accounts/sync_all', { method: 'POST' }),
  accountImportTdata: (formData) => req('/accounts/import_tdata', { method: 'POST', body: formData }),
  accountImportSession: (formData) => req('/accounts/import_session', { method: 'POST', body: formData }),
  accountImportString: (body) => req('/accounts/import_string', { method: 'POST', body: JSON.stringify(body) }),
  accountsBulkPatch: (body) => req('/accounts/bulk', { method: 'PATCH', body: JSON.stringify(body) }),
  accountsBulkDelete: (ids) => req('/accounts/bulk', { method: 'DELETE', body: JSON.stringify({ ids }) }),

  groupsBulkPatch: (body) => req('/groups/bulk', { method: 'PATCH', body: JSON.stringify(body) }),

  joinOne: (acc_id, chat_id) => req(`/accounts/${acc_id}/groups/${chat_id}/join`, { method: 'POST' }),
  joinBatch: (acc_id, body) => req(`/accounts/${acc_id}/join_batch`, { method: 'POST', body: JSON.stringify(body) }),
  joinStop: (acc_id) => req(`/accounts/${acc_id}/join_stop`, { method: 'POST' }),
  joinStatus: (acc_id) => req(`/accounts/${acc_id}/join_status`),

  leaveOne: (acc_id, chat_id) => req(`/accounts/${acc_id}/groups/${chat_id}/leave`, { method: 'POST' }),
  leaveAll: (acc_id, body) => req(`/accounts/${acc_id}/leave_all`, { method: 'POST', body: JSON.stringify(body) }),
  leaveStop: (acc_id) => req(`/accounts/${acc_id}/leave_stop`, { method: 'POST' }),
  leaveStatus: (acc_id) => req(`/accounts/${acc_id}/leave_status`),

  setProfile: (acc_id, body) => req(`/accounts/${acc_id}/profile`, { method: 'POST', body: JSON.stringify(body) }),
  setUsername: (acc_id, username) => req(`/accounts/${acc_id}/username`, { method: 'POST', body: JSON.stringify({ username }) }),


  proxies: () => req('/proxies'),
  proxyStats: () => req('/proxies/stats'),
  proxyAdd: (body) => req('/proxies', { method: 'POST', body: JSON.stringify(body) }),
  proxyBulk: (body) => req('/proxies/bulk', { method: 'POST', body: JSON.stringify(body) }),
  proxyCheck: (id) => req(`/proxies/${id}/check`, { method: 'POST' }),
  proxyCheckAll: () => req('/proxies/check_all', { method: 'POST' }),
  proxyBulkCheck: (ids) => req('/proxies/bulk/_check', { method: 'POST', body: JSON.stringify({ ids }) }),
  proxyDelete: (id) => req(`/proxies/${id}`, { method: 'DELETE' }),
  proxiesBulkDelete: (ids, force = false) => req('/proxies/bulk/_delete', { method: 'DELETE', body: JSON.stringify({ ids, force }) }),
  proxyAssign: (id, body) => req(`/proxies/${id}/assign`, { method: 'POST', body: JSON.stringify(body) }),
  proxyAutoAssign: (body) => req('/proxies/auto_assign', { method: 'POST', body: JSON.stringify(body || {}) }),
  setPhoto: (acc_id, formData) => req(`/accounts/${acc_id}/photo`, { method: 'POST', body: formData }),
  delPhoto: (acc_id) => req(`/accounts/${acc_id}/photo`, { method: 'DELETE' }),

  settings: () => req('/settings'),
  settingsSave: (items) => req('/settings', { method: 'PUT', body: JSON.stringify(items) }),

  inboxThreads: (p = {}) => req('/inbox/threads' + (qs(p) ? '?' + qs(p) : '')),
  inboxMessages: (chat_id, p = {}) => req(`/inbox/threads/${chat_id}/messages` + (qs(p) ? '?' + qs(p) : '')),
  inboxSend: (chat_id, body) => req(`/inbox/threads/${chat_id}/send`, { method: 'POST', body: JSON.stringify(body) }),
  inboxSendMedia: (chat_id, formData) => req(`/inbox/threads/${chat_id}/send_media`, { method: 'POST', body: formData }),
  inboxSendAlbum: (chat_id, formData) => req(`/inbox/threads/${chat_id}/send_album`, { method: 'POST', body: formData }),
  inboxRead: (chat_id) => req(`/inbox/threads/${chat_id}/read`, { method: 'POST' }),
  inboxProfile: (user_id, p = {}) => req(`/inbox/profile/${user_id}` + (qs(p) ? '?' + qs(p) : '')),
  inboxFetchBlobUrl: async (path) => {
    const token = auth.getToken()
    const r = await fetch(BASE + path, { headers: token ? { Authorization: `Bearer ${token}` } : {} })
    if (!r.ok) throw new Error(`${r.status}`)
    const blob = await r.blob()
    return URL.createObjectURL(blob)
  },

  pools: () => req('/pools'),
  poolCreate: (body) => req('/pools', { method: 'POST', body: JSON.stringify(body) }),
  poolDelete: (id) => req(`/pools/${id}`, { method: 'DELETE' }),
  poolReset: (id) => req(`/pools/${id}/reset`, { method: 'POST' }),
  poolAddText: (id, values) => req(`/pools/${id}/entries`, { method: 'POST', body: JSON.stringify({ values }) }),
  poolAddFiles: (id, formData) => req(`/pools/${id}/entries/files`, { method: 'POST', body: formData }),
  poolClear: (id) => req(`/pools/${id}/entries`, { method: 'DELETE' }),
  poolApply: (account_id, body) => req(`/pools/apply/${account_id}`, { method: 'POST', body: JSON.stringify(body) }),

  lists: () => req('/lists'),
  listCreate: (body) => req('/lists', { method: 'POST', body: JSON.stringify(body) }),
  listPatch: (id, body) => req(`/lists/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  listDelete: (id) => req(`/lists/${id}`, { method: 'DELETE' }),
  listsBulkDelete: (ids) => req('/lists/bulk/_delete', { method: 'DELETE', body: JSON.stringify({ ids }) }),
  listImport: (id, text, dry_run = false) => req(`/lists/${id}/import`, { method: 'POST', body: JSON.stringify({ text, dry_run }) }),
  listGroups: (id, p = {}) => req(`/lists/${id}/groups` + (qs(p) ? '?' + qs(p) : '')),
  listAddMembers: (id, chat_ids) => req(`/lists/${id}/members`, { method: 'POST', body: JSON.stringify({ chat_ids }) }),
  listRemoveMembers: (id, chat_ids) => req(`/lists/${id}/members`, { method: 'DELETE', body: JSON.stringify({ chat_ids }) }),
  listFacets: () => req('/lists/_facets'),
  listAutotag: () => req('/lists/_autotag', { method: 'POST' }),
  parserStatus: () => req('/lists/parser/status'),
  parserUpload: (fd) => req('/lists/parser/upload', { method: 'POST', body: fd }),

  balancerPlan: (p = {}) => req('/balancer/plan' + (qs(p) ? '?' + qs(p) : '')),
  balancerApply: (body) => req('/balancer/apply', { method: 'POST', body: JSON.stringify(body || {}) }),  // body: {min_delay,max_delay,max_per_account,mode,use_reserves}
  balancerStats: () => req('/balancer/stats'),

  discoveryQueries: () => req('/discovery/queries'),
  discoveryQueryCreate: (body) => req('/discovery/queries', { method: 'POST', body: JSON.stringify(body) }),
  discoveryQueryPatch: (id, body) => req(`/discovery/queries/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  discoveryQueryDelete: (id) => req(`/discovery/queries/${id}`, { method: 'DELETE' }),
  discoverySeedDefaults: () => req('/discovery/queries/_seed', { method: 'POST' }),
  discoveryResults: (p = {}) => req('/discovery/results' + (qs(p) ? '?' + qs(p) : '')),
  discoveryApprove: (id, list_id) => req(`/discovery/results/${id}/approve`, { method: 'POST', body: JSON.stringify({ list_id: list_id || null }) }),
  discoveryReject: (id) => req(`/discovery/results/${id}/reject`, { method: 'POST' }),
  discoveryRun: (p = {}) => req('/discovery/run' + (qs(p) ? '?' + qs(p) : ''), { method: 'POST' }),
  discoveryResultsBulk: (body) => req('/discovery/results/bulk', { method: 'POST', body: JSON.stringify(body) }),
  discoveryStats: () => req('/discovery/stats'),
  discoveryStatus: () => req('/discovery/status'),
  discoverySettings: () => req('/discovery/settings'),
  discoverySettingsSave: (body) => req('/discovery/settings', { method: 'PUT', body: JSON.stringify(body) }),
  discoveryCatalog: () => req('/discovery/catalog'),
  discoveryGeoGenerate: (body) => req('/discovery/queries/_generate_geo', { method: 'POST', body: JSON.stringify(body) }),

  leads: (p = {}) => req('/leads' + (qs(p) ? '?' + qs(p) : '')),
  leadStats: (p = {}) => req('/leads/stats' + (qs(p) ? '?' + qs(p) : '')),
  leadGet: (id) => req(`/leads/${id}`),
  leadClaim: (id) => req(`/leads/${id}/claim`, { method: 'POST' }),
  leadRelease: (id) => req(`/leads/${id}/release`, { method: 'POST' }),
  leadPatch: (id, body) => req(`/leads/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  leadsBulk: (body) => req('/leads/bulk', { method: 'POST', body: JSON.stringify(body) }),
  leadBackfill: () => req('/leads/_backfill', { method: 'POST' }),

  warmupSummary: () => req('/warmup/summary'),
  warmupPrograms: () => req('/warmup/programs'),
  warmupSettings: () => req('/warmup/settings'),
  warmupSettingsSave: (body) => req('/warmup/settings', { method: 'PUT', body: JSON.stringify(body) }),
  warmupSessions: (p = {}) => req('/warmup/sessions' + (qs(p) ? '?' + qs(p) : '')),
  warmupSession: (id) => req(`/warmup/sessions/${id}`),
  warmupStart: (account_id, program = 'standard_14d') => req('/warmup/sessions/_start', { method: 'POST', body: JSON.stringify({ account_id, program }) }),
  warmupBulkStart: (account_ids, program = 'standard_14d') => req('/warmup/sessions/_bulk_start', { method: 'POST', body: JSON.stringify({ account_ids, program }) }),
  warmupPause: (id) => req(`/warmup/sessions/${id}/pause`, { method: 'POST' }),
  warmupResume: (id) => req(`/warmup/sessions/${id}/resume`, { method: 'POST' }),
  warmupCancel: (id) => req(`/warmup/sessions/${id}/cancel`, { method: 'POST' }),
  warmupTick: (limit = 20) => req(`/warmup/_tick?limit=${limit}`, { method: 'POST' }),

  // ===== Orchestrator =====
  orchestratorSettings: () => req('/orchestrator/settings'),
  orchestratorSettingsSave: (body) => req('/orchestrator/settings', { method: 'PUT', body: JSON.stringify(body) }),
  orchestratorStatus: () => req('/orchestrator/status'),
  orchestratorCoveragePreview: () => req('/orchestrator/coverage/preview', { method: 'POST' }),
  orchestratorCoverageApply: (mode = 'paced') => req('/orchestrator/coverage/apply', { method: 'POST', body: JSON.stringify({ mode }) }),
  orchestratorCoverageTick: () => req('/orchestrator/coverage/_tick', { method: 'POST' }),
  orchestratorJoinSession: () => req('/orchestrator/scheduler/_join_session', { method: 'POST' }),
  orchestratorDiscoverySession: () => req('/orchestrator/scheduler/_discovery_session', { method: 'POST' }),
  orchestratorFailoverScan: () => req('/orchestrator/failover/_scan', { method: 'POST' }),
  orchestratorReassign: (account_id) => req('/orchestrator/failover/reassign', { method: 'POST', body: JSON.stringify({ account_id }) }),
  orchestratorJournal: (p = {}) => req('/orchestrator/journal' + (qs(p) ? '?' + qs(p) : '')),
  orchestratorAuditReserves: () => req('/orchestrator/audit/_reserves', { method: 'POST' }),
  orchestratorAutopilotTimeline: () => req('/orchestrator/autopilot/timeline'),
}
