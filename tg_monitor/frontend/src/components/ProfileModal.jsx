import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { api } from '../api.js'
import Modal from './Modal.jsx'
import Avatar from './Avatar.jsx'

export default function ProfileModal({ userId, name, accountId, onClose }) {
  const { t } = useTranslation()
  const [profile, setProfile] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    let live = true
    setLoading(true); setError(null)
    api.inboxProfile(userId, accountId ? { account_id: accountId } : {})
      .then((p) => { if (live) setProfile(p) })
      .catch((e) => { if (live) setError(e.message) })
      .finally(() => { if (live) setLoading(false) })
    return () => { live = false }
  }, [userId, accountId])

  const fullName = profile
    ? [profile.first_name, profile.last_name].filter(Boolean).join(' ') || profile.username || `id${profile.user_id}`
    : (name || `id${userId}`)

  return (
    <Modal title={t('inbox.profile.title', 'TG Profile')} onClose={onClose}>
      <div className="flex items-center gap-4">
        <Avatar peerId={userId} name={fullName} accountId={accountId} size={72} />
        <div className="min-w-0">
          <div className="text-lg font-semibold text-ink-100 truncate">{fullName}</div>
          {profile?.username && (
            <a href={`https://t.me/${profile.username}`} target="_blank" rel="noreferrer"
               className="text-sm text-sky-400 hover:underline">@{profile.username}</a>
          )}
          <div className="text-xs text-ink-500 mt-1">id {userId}</div>
        </div>
      </div>

      {loading && <div className="text-sm text-ink-400">{t('common.loading', 'Loading…')}</div>}
      {error && <div className="text-sm text-rose-400 bg-rose-950/30 border border-rose-900/40 rounded p-2">{error}</div>}

      {profile && (
        <div className="space-y-3">
          {profile.bio && (
            <div>
              <div className="text-xs uppercase tracking-wide text-ink-500 mb-1">{t('inbox.profile.bio', 'Bio')}</div>
              <div className="text-sm text-ink-200 whitespace-pre-wrap">{profile.bio}</div>
            </div>
          )}
          {profile.phone && (
            <Field label={t('inbox.profile.phone', 'Phone')} value={'+' + profile.phone} />
          )}
          <div className="grid grid-cols-2 gap-2 text-sm">
            <Field label={t('inbox.profile.commonChats', 'Common chats')} value={profile.common_chats_count ?? 0} />
            <Field label={t('inbox.profile.status', 'Status')} value={profile.status || '—'} />
          </div>
          <div className="flex flex-wrap gap-1.5">
            {profile.is_premium && <Badge color="amber">premium</Badge>}
            {profile.is_bot && <Badge color="violet">bot</Badge>}
            {profile.is_verified && <Badge color="sky">verified</Badge>}
            {profile.is_scam && <Badge color="rose">scam</Badge>}
          </div>
        </div>
      )}
    </Modal>
  )
}

function Field({ label, value }) {
  return (
    <div>
      <div className="text-2xs uppercase tracking-wide text-ink-500">{label}</div>
      <div className="text-sm text-ink-200">{value}</div>
    </div>
  )
}

const BADGE_CLS = {
  amber: 'bg-amber-900/40 text-amber-300',
  violet: 'bg-violet-900/40 text-violet-300',
  sky: 'bg-sky-900/40 text-sky-300',
  rose: 'bg-rose-900/40 text-rose-300',
}

function Badge({ color = 'sky', children }) {
  return <span className={`text-2xs px-2 py-0.5 rounded ${BADGE_CLS[color] || BADGE_CLS.sky}`}>{children}</span>
}
