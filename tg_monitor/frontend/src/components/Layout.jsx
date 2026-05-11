import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import {
  LayoutDashboard, Sparkles, Inbox as InboxIcon,
  Radar, MessageSquare, Hash,
  Users, Flame, Network, BookOpen,
  Send, CreditCard, Settings as SettingsIcon, Bell, KeyRound,
  LogOut, Sliders, Cpu,
} from 'lucide-react'
import { subscribe } from '../socket.js'
import { auth } from '../auth.js'
import LangSwitcher from './LangSwitcher.jsx'
import BrandMark from './BrandMark.jsx'

export default function Layout() {
  const { t } = useTranslation()
  const [online, setOnline] = useState(false)
  const user = auth.getUser()
  const navigate = useNavigate()

  useEffect(() => subscribe((m) => {
    if (m.event === '__status') setOnline(!!m.data?.connected)
  }), [])

  const logout = () => { auth.clear(); navigate('/login', { replace: true }) }

  // 4 секции по новой ИА: Центр / Охота / Парк / Настройки.
  // Балансировщик скрыт в Парк (это техническая сущность),
  // Lists слит в "Чаты" логически (страница пока есть, но в навигации одной строкой).
  const sections = [
    {
      key: 'core',
      items: [
        { to: '/',       label: t('nav.dashboard'), icon: LayoutDashboard, end: true },
        { to: '/leads',  label: t('nav.leads'),     icon: Sparkles },
        { to: '/inbox',  label: t('nav.inbox'),     icon: InboxIcon },
      ],
    },
    {
      key: 'hunt',
      items: [
        { to: '/radar',    label: t('nav.radar'),    icon: Radar },
        { to: '/groups',   label: t('nav.chats'),    icon: MessageSquare },
        { to: '/lists',    label: t('nav.lists'),    icon: BookOpen },
        { to: '/keywords', label: t('nav.keywords'), icon: Hash },
      ],
    },
    {
      key: 'park',
      items: [
        { to: '/accounts',     label: t('nav.accounts'),     icon: Users },
        { to: '/warmup',       label: t('nav.warmup'),       icon: Flame },
        { to: '/orchestrator', label: t('nav.orchestrator'), icon: Cpu },
        { to: '/balancer',     label: t('nav.balancer'),     icon: Sliders },
        { to: '/proxies',  label: t('nav.proxies'),  icon: Network },
        { to: '/pools',    label: t('nav.pools'),    icon: BookOpen },
      ],
    },
    {
      key: 'settings',
      items: [
        { to: '/delivery',     label: t('nav.delivery'),     icon: Send,        badge: 'soon' },
        { to: '/billing',      label: t('nav.billing'),      icon: CreditCard,  badge: 'soon' },
        { to: '/notifications',label: t('nav.notifications'),icon: Bell,        badge: 'soon' },
        { to: '/api-keys',     label: t('nav.apiKeys'),      icon: KeyRound,    badge: 'soon' },
        { to: '/settings',     label: t('nav.settings'),     icon: SettingsIcon },
      ],
    },
  ]

  return (
    <div className="flex brand-bg-grad min-h-screen">
      <aside className="w-60 shrink-0 sticky top-0 h-screen border-r border-ink-800 bg-ink-900/70 backdrop-blur flex flex-col z-20">
        {/* Бренд */}
        <div className="px-4 py-4 border-b border-ink-800 flex items-center gap-3">
          <BrandMark size={36} />
          <div className="flex-1 min-w-0">
            <div className="font-semibold text-ink-100 tracking-tight leading-none text-base">{t('brand.name')}</div>
            <div className="text-2xs text-ink-500 mt-1.5 truncate">{t('brand.tagline')}</div>
          </div>
        </div>

        {/* Навигация */}
        <nav className="flex-1 overflow-y-auto py-3">
          {sections.map((sec) => (
            <div key={sec.key} className="mb-4 px-2">
              <div className="px-2.5 pb-1.5 text-[10px] uppercase tracking-[0.08em] text-ink-500 font-semibold">
                {t(`nav.sections.${sec.key}`)}
              </div>
              {sec.items.map((n) => (
                <NavLink
                  key={n.to}
                  to={n.to}
                  end={n.end}
                  className={({ isActive }) =>
                    `group flex items-center gap-2.5 px-2.5 py-2 rounded-md text-sm transition-colors mt-px ${
                      isActive
                        ? 'bg-brand-500/15 text-brand-100 ring-1 ring-inset ring-brand-500/25'
                        : 'text-ink-300 hover:text-ink-100 hover:bg-ink-800/50'
                    }`
                  }
                >
                  {({ isActive }) => (
                    <>
                      <n.icon size={16} className={isActive ? 'text-brand-300' : 'text-ink-400 group-hover:text-ink-200'} strokeWidth={2} />
                      <span className="flex-1 truncate">{n.label}</span>
                      {n.badge && (
                        <span className="text-[9px] uppercase tracking-wider px-1 py-px rounded bg-ink-800 text-ink-400 font-medium">
                          {n.badge}
                        </span>
                      )}
                    </>
                  )}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>

        {/* Юзер-футер */}
        <div className="border-t border-ink-800 bg-ink-950/40 p-3 space-y-2">
          <div className="group flex items-center gap-2.5 rounded-lg border border-ink-800 bg-ink-900/60 hover:border-ink-700 transition-colors p-2">
            <div className="relative shrink-0">
              <div className="w-9 h-9 rounded-full bg-gradient-to-br from-brand-400 to-brand-700 flex items-center justify-center text-sm font-semibold text-white shadow-glow-brand">
                {(user?.username || '?').slice(0, 1).toUpperCase()}
              </div>
              <span className={`absolute -bottom-0.5 -right-0.5 w-2.5 h-2.5 rounded-full ring-2 ring-ink-900 ${online ? 'bg-emerald-400' : 'bg-ink-600'}`} />
            </div>
            <div className="flex-1 min-w-0">
              <div className="text-sm font-medium text-ink-100 truncate leading-tight">{user?.username || '—'}</div>
              <div className="text-2xs text-ink-500 capitalize leading-tight mt-0.5">{user?.role || t('nav.guest')}</div>
            </div>
            <button
              onClick={logout}
              title={t('nav.logout')}
              aria-label={t('nav.logout')}
              className="shrink-0 p-1.5 rounded-md text-ink-500 opacity-0 group-hover:opacity-100 hover:text-rose-300 hover:bg-rose-500/10 transition-all"
            >
              <LogOut size={14} />
            </button>
          </div>
          <LangSwitcher />
        </div>
      </aside>

      <main className="flex-1 min-w-0 p-6">
        <Outlet />
      </main>
    </div>
  )
}
