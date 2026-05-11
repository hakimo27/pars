import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { api } from '../api.js'
import { auth } from '../auth.js'
import LangSwitcher from '../components/LangSwitcher.jsx'

export default function Login() {
  const { t } = useTranslation()
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const nav = useNavigate()

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true); setError(null)
    try {
      const r = await api.login(username, password)
      auth.setSession(r.access_token, r.user)
      nav('/', { replace: true })
    } catch (e) { setError(e.message) }
    finally { setBusy(false) }
  }

  return (
    <div className="min-h-screen flex items-center justify-center p-4 bg-zinc-950">
      <form onSubmit={submit} className="w-full max-w-sm space-y-4 bg-zinc-900 border border-zinc-800 rounded-lg p-6">
        <div className="text-center space-y-1">
          <div className="text-xl font-semibold">{t('login.appName')}</div>
          <div className="text-sm text-zinc-500">{t('login.subtitle')}</div>
        </div>
        <LangSwitcher />
        <label className="block">
          <span className="text-xs text-zinc-400">{t('login.username')}</span>
          <input value={username} onChange={(e) => setUsername(e.target.value)} autoFocus autoComplete="username"
                 className="mt-1 w-full px-3 py-2 bg-zinc-950 border border-zinc-800 rounded text-sm" />
        </label>
        <label className="block">
          <span className="text-xs text-zinc-400">{t('login.password')}</span>
          <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password"
                 className="mt-1 w-full px-3 py-2 bg-zinc-950 border border-zinc-800 rounded text-sm" />
        </label>
        {error && <div className="text-sm text-rose-400 bg-rose-950/30 border border-rose-900/40 rounded p-2">{error}</div>}
        <button disabled={busy || !username || !password} className="w-full px-3 py-2 rounded bg-emerald-700 hover:bg-emerald-600 disabled:opacity-50 text-sm">
          {busy ? t('login.submitting') : t('login.submit')}
        </button>
        <div className="text-xs text-zinc-500 text-center">
          {t('login.envHint')}
        </div>
      </form>
    </div>
  )
}
