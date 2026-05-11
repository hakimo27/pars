const KEY = 'tg_monitor_token'
const USER_KEY = 'tg_monitor_user'

export const auth = {
  getToken: () => localStorage.getItem(KEY),
  getUser: () => {
    try { return JSON.parse(localStorage.getItem(USER_KEY) || 'null') } catch { return null }
  },
  setSession: (token, user) => {
    localStorage.setItem(KEY, token)
    localStorage.setItem(USER_KEY, JSON.stringify(user))
  },
  clear: () => {
    localStorage.removeItem(KEY)
    localStorage.removeItem(USER_KEY)
  },
  isAuthed: () => !!localStorage.getItem(KEY),
}
