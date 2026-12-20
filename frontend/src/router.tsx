import { lazy, Suspense } from 'react'
import { createBrowserRouter, Navigate } from 'react-router'
import { Home, PublicOnly, RequireAuth, RequirePermission } from './components/layout/RouteGuards'
import { AppShell } from './components/layout/AppShell'
import { LoginPage } from './pages/LoginPage'
import { AcceptInvitePage, ForgotPasswordPage, ResetPasswordPage } from './pages/PasswordPages'
import { TicketsPage } from './pages/TicketsPage'
import { NotFoundPage } from './pages/NotFoundPage'

// Heavier screens (charts, rich forms) load on demand to keep the first paint small.
const DashboardPage = lazy(() => import('./pages/DashboardPage').then((m) => ({ default: m.DashboardPage })))
const TicketDetailPage = lazy(() => import('./pages/TicketDetailPage').then((m) => ({ default: m.TicketDetailPage })))
const NewTicketPage = lazy(() => import('./pages/NewTicketPage').then((m) => ({ default: m.NewTicketPage })))
const ProfilePage = lazy(() => import('./pages/ProfilePage').then((m) => ({ default: m.ProfilePage })))
const DesignSystemPage = lazy(() => import('./pages/DesignSystemPage').then((m) => ({ default: m.DesignSystemPage })))
const KnowledgePage = lazy(() => import('./pages/KnowledgePage').then((m) => ({ default: m.KnowledgePage })))
const ArticlePage = lazy(() => import('./pages/ArticlePage').then((m) => ({ default: m.ArticlePage })))
const ArticleEditorPage = lazy(() => import('./pages/ArticleEditorPage').then((m) => ({ default: m.ArticleEditorPage })))
const CopilotPage = lazy(() => import('./pages/CopilotPage').then((m) => ({ default: m.CopilotPage })))
const AdminLayout = lazy(() => import('./pages/admin/AdminLayout').then((m) => ({ default: m.AdminLayout })))
const UsersPage = lazy(() => import('./pages/admin/UsersPage').then((m) => ({ default: m.UsersPage })))
const RolesPage = lazy(() => import('./pages/admin/RolesPage').then((m) => ({ default: m.RolesPage })))
const DepartmentsPage = lazy(() => import('./pages/admin/DepartmentsPage').then((m) => ({ default: m.DepartmentsPage })))
const CategoriesPage = lazy(() => import('./pages/admin/CategoriesPage').then((m) => ({ default: m.CategoriesPage })))
const GroupsPage = lazy(() => import('./pages/admin/GroupsPage').then((m) => ({ default: m.GroupsPage })))
const PortalPage = lazy(() => import('./pages/PortalPage').then((m) => ({ default: m.PortalPage })))
const SlaPage = lazy(() => import('./pages/admin/SlaPage').then((m) => ({ default: m.SlaPage })))
const IntegrationsPage = lazy(() => import('./pages/admin/IntegrationsPage').then((m) => ({ default: m.IntegrationsPage })))
const ModelsPage = lazy(() => import('./pages/admin/ModelsPage').then((m) => ({ default: m.ModelsPage })))
const AutomationLayout = lazy(() => import('./pages/automation/AutomationPages').then((m) => ({ default: m.AutomationLayout })))
const RequestsPage = lazy(() => import('./pages/automation/AutomationPages').then((m) => ({ default: m.RequestsPage })))
const EnvironmentPage = lazy(() => import('./pages/automation/AutomationPages').then((m) => ({ default: m.EnvironmentPage })))
const NewRequestPage = lazy(() => import('./pages/automation/NewRequestPage').then((m) => ({ default: m.NewRequestPage })))
const RequestDetailPage = lazy(() => import('./pages/automation/RequestDetailPage').then((m) => ({ default: m.RequestDetailPage })))
const ApprovalsPage = lazy(() => import('./pages/manage/ApprovalsPage').then((m) => ({ default: m.ApprovalsPage })))
const ReportsPage = lazy(() => import('./pages/manage/ReportsPage').then((m) => ({ default: m.ReportsPage })))
const DepartmentsViewPage = lazy(() => import('./pages/manage/DepartmentsViewPage').then((m) => ({ default: m.DepartmentsViewPage })))
const AuditPage = lazy(() => import('./pages/admin/AuditPage').then((m) => ({ default: m.AuditPage })))

export const router = createBrowserRouter([
  { path: '/login', element: <PublicOnly><LoginPage /></PublicOnly> },
  { path: '/forgot-password', element: <ForgotPasswordPage /> },
  { path: '/reset-password', element: <ResetPasswordPage /> },
  { path: '/accept-invite', element: <AcceptInvitePage /> },
  { path: '/design-system', element: <Suspense fallback={null}><DesignSystemPage /></Suspense> },
  {
    element: (
      <RequireAuth>
        <AppShell />
      </RequireAuth>
    ),
    children: [
      { index: true, element: <Home /> },
      { path: 'portal', element: <PortalPage /> },
      // Management console (IT Manager, Owner)
      { path: 'manage', element: <RequirePermission permission="dashboard.view"><DashboardPage /></RequirePermission> },
      { path: 'manage/approvals', element: <RequirePermission permission="dashboard.view"><ApprovalsPage /></RequirePermission> },
      { path: 'manage/reports', element: <RequirePermission permission="analytics.view"><ReportsPage /></RequirePermission> },
      { path: 'manage/departments', element: <RequirePermission permission="dashboard.view"><DepartmentsViewPage /></RequirePermission> },
      { path: 'dashboard', element: <Navigate to="/manage" replace /> },
      // Agent workspace (IT engineers): their own groups' queue
      { path: 'agent', element: <RequirePermission permission="ticket.update"><TicketsPage /></RequirePermission> },
      { path: 'tickets', element: <TicketsPage /> },
      { path: 'tickets/new', element: <NewTicketPage /> },
      { path: 'tickets/:id', element: <TicketDetailPage /> },
      { path: 'kb', element: <RequirePermission permission="kb.read"><KnowledgePage /></RequirePermission> },
      { path: 'kb/new', element: <RequirePermission permission="kb.write"><ArticleEditorPage /></RequirePermission> },
      { path: 'kb/:id', element: <RequirePermission permission="kb.read"><ArticlePage /></RequirePermission> },
      { path: 'kb/:id/edit', element: <RequirePermission permission="kb.write"><ArticleEditorPage /></RequirePermission> },
      { path: 'copilot', element: <RequirePermission permission="copilot.use"><CopilotPage /></RequirePermission> },
      { path: 'copilot/:id', element: <RequirePermission permission="copilot.use"><CopilotPage /></RequirePermission> },
      {
        path: 'automation',
        element: <RequirePermission permission="automation.request"><AutomationLayout /></RequirePermission>,
        children: [
          { index: true, element: <RequestsPage /> },
          { path: 'new', element: <NewRequestPage /> },
          { path: 'environment', element: <EnvironmentPage /> },
          { path: 'requests/:id', element: <RequestDetailPage /> },
        ],
      },
      { path: 'profile', element: <ProfilePage /> },
      {
        path: 'admin',
        element: <AdminLayout />,
        children: [
          { path: 'users', element: <RequirePermission permission="user.manage"><UsersPage /></RequirePermission> },
          { path: 'roles', element: <RequirePermission permission="role.manage"><RolesPage /></RequirePermission> },
          { path: 'departments', element: <RequirePermission permission="department.manage"><DepartmentsPage /></RequirePermission> },
          { path: 'categories', element: <RequirePermission permission="category.manage"><CategoriesPage /></RequirePermission> },
          { path: 'groups', element: <RequirePermission permission="category.manage"><GroupsPage /></RequirePermission> },
          { path: 'sla', element: <RequirePermission permission="sla.configure"><SlaPage /></RequirePermission> },
          { path: 'integrations', element: <RequirePermission permission="settings.manage"><IntegrationsPage /></RequirePermission> },
          { path: 'models', element: <RequirePermission permission="ai.configure"><ModelsPage /></RequirePermission> },
          { path: 'audit', element: <RequirePermission permission="audit.read"><AuditPage /></RequirePermission> },
        ],
      },
      { path: '*', element: <NotFoundPage /> },
    ],
  },
])
