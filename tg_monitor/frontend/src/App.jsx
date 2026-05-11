import { Navigate, Route, Routes } from 'react-router-dom'
import Layout from './components/Layout.jsx'
import SoonPage from './components/SoonPage.jsx'
import { auth } from './auth.js'
import { Send, CreditCard, Bell, KeyRound } from 'lucide-react'

import Login from './pages/Login.jsx'
import Dashboard from './pages/Dashboard.jsx'
import Accounts from './pages/Accounts.jsx'
import Proxies from './pages/Proxies.jsx'
import Balancer from './pages/Balancer.jsx'
import Inbox from './pages/Inbox.jsx'
import Messages from './pages/Messages.jsx'
import Groups from './pages/Groups.jsx'
import Keywords from './pages/Keywords.jsx'
import Pools from './pages/Pools.jsx'
import Lists from './pages/Lists.jsx'
import Discovery from './pages/Discovery.jsx'
import Leads from './pages/Leads.jsx'
import Warmup from './pages/Warmup.jsx'
import Orchestrator from './pages/Orchestrator.jsx'
import OrchestratorJournal from './pages/OrchestratorJournal.jsx'
import Settings from './pages/Settings.jsx'

function Guard({ children }) {
  if (!auth.isAuthed()) return <Navigate to="/login" replace />
  return children
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/" element={<Guard><Layout /></Guard>}>
        <Route index element={<Dashboard />} />
        <Route path="leads"         element={<Leads />} />
        <Route path="inbox"         element={<Inbox />} />

        <Route path="radar"         element={<Discovery />} />
        <Route path="discovery"     element={<Navigate to="/radar" replace />} />
        <Route path="groups"        element={<Groups />} />
        <Route path="keywords"      element={<Keywords />} />
        <Route path="lists"         element={<Lists />} />

        <Route path="accounts"      element={<Accounts />} />
        <Route path="warmup"        element={<Warmup />} />
        <Route path="orchestrator"  element={<Orchestrator />} />
        <Route path="orchestrator/journal" element={<OrchestratorJournal />} />
        <Route path="balancer"      element={<Balancer />} />
        <Route path="proxies"       element={<Proxies />} />
        <Route path="pools"         element={<Pools />} />

        <Route path="delivery"      element={<SoonPage titleKey="delivery.title" subtitleKey="delivery.subtitle" icon={Send} features={['delivery.feature.tg','delivery.feature.webhook','delivery.feature.email','delivery.feature.csv']} />} />
        <Route path="billing"       element={<SoonPage titleKey="billing.title" subtitleKey="billing.subtitle" icon={CreditCard} features={['billing.feature.plans','billing.feature.usage','billing.feature.invoices']} />} />
        <Route path="notifications" element={<SoonPage titleKey="notifications.title" subtitleKey="notifications.subtitle" icon={Bell} features={['notifications.feature.push','notifications.feature.tg','notifications.feature.filter']} />} />
        <Route path="api-keys"      element={<SoonPage titleKey="apiKeys.title" subtitleKey="apiKeys.subtitle" icon={KeyRound} features={['apiKeys.feature.create','apiKeys.feature.scope','apiKeys.feature.audit']} />} />

        <Route path="messages"      element={<Messages />} />
        <Route path="settings"      element={<Settings />} />
      </Route>
    </Routes>
  )
}
