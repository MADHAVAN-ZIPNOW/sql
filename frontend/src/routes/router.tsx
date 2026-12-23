import { createBrowserRouter } from 'react-router-dom'
import { AppShell } from '@/components/layout/AppShell'
import AcceptInvitePage from '@/pages/AcceptInvitePage'
import AssistantPage from '@/pages/AssistantPage'
import DashboardDetailPage from '@/pages/DashboardDetailPage'
import DashboardsPage from '@/pages/DashboardsPage'
import EditorPage from '@/pages/EditorPage'
import HistoryPage from '@/pages/HistoryPage'
import SavedQueriesPage from '@/pages/SavedQueriesPage'
import ConnectionsPage from '@/pages/ConnectionsPage'
import SchemaExplorerPage from '@/pages/SchemaExplorerPage'
import SettingsPage from '@/pages/SettingsPage'
import TeamPage from '@/pages/TeamPage'
import AnalyticsPage from '@/pages/AnalyticsPage'
import AuditPage from '@/pages/AuditPage'
import PlatformAdminPage from '@/pages/PlatformAdminPage'
import SubscriptionPage from '@/pages/SubscriptionPage'
import DashboardPage from '@/pages/DashboardPage'
import ForgotPasswordPage from '@/pages/ForgotPasswordPage'
import LoginPage from '@/pages/LoginPage'
import NotFoundPage from '@/pages/NotFoundPage'
import RegisterPage from '@/pages/RegisterPage'
import ResetPasswordPage from '@/pages/ResetPasswordPage'
import VerifyEmailPage from '@/pages/VerifyEmailPage'
import { ProtectedRoute } from './ProtectedRoute'

export const routes = [
  { path: '/login', element: <LoginPage /> },
  { path: '/register', element: <RegisterPage /> },
  { path: '/forgot-password', element: <ForgotPasswordPage /> },
  { path: '/reset-password', element: <ResetPasswordPage /> },
  { path: '/verify-email', element: <VerifyEmailPage /> },
  {
    element: <ProtectedRoute />,
    children: [{
      element: <AppShell />,
      children: [
        { index: true, element: <DashboardPage /> },
        { path: 'connections', element: <ConnectionsPage /> },
        { path: 'schema', element: <SchemaExplorerPage /> },
        { path: 'assistant', element: <AssistantPage /> },
        { path: 'editor', element: <EditorPage /> },
        { path: 'history', element: <HistoryPage /> },
        { path: 'saved', element: <SavedQueriesPage /> },
        { path: 'dashboards', element: <DashboardsPage /> },
        { path: 'dashboards/:id', element: <DashboardDetailPage /> },
        { path: 'team', element: <TeamPage /> },
        { path: 'settings', element: <SettingsPage /> },
        { path: 'accept-invite', element: <AcceptInvitePage /> },
        { path: 'analytics', element: <AnalyticsPage /> },
        { path: 'audit', element: <AuditPage /> },
        { path: 'subscription', element: <SubscriptionPage /> },
        { path: 'admin', element: <PlatformAdminPage /> },
      ],
    }],
  },
  { path: '*', element: <NotFoundPage /> },
]

export const createRouter = () => createBrowserRouter(routes)
