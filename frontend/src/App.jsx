import React, { useEffect, useState } from 'react'
import { Navbar } from './components/Navbar'
import { AuthProvider, useAuth } from './context/AuthContext'
import { AdminDashboard } from './pages/AdminDashboard'
import { AgentDashboard } from './pages/AgentDashboard'
import { AuthPage } from './pages/AuthPage'
import { CustomerDashboard } from './pages/CustomerDashboard'

function WorkspaceRouter() {
  const { user, loading } = useAuth()
  const [adminView, setAdminView] = useState('admin')

  useEffect(() => {
    if (user?.role === 'ADMIN') {
      setAdminView('admin')
    }
  }, [user?.role])

  if (loading) {
    return (
      <div className="auth-wrapper">
        <div className="card">Loading SupportOps workspace...</div>
      </div>
    )
  }

  if (!user) {
    return <AuthPage />
  }

  return (
    <>
      <Navbar activeView={adminView} onChangeView={setAdminView} />
      {user.role === 'CUSTOMER' && <CustomerDashboard />}
      {user.role === 'AGENT' && <AgentDashboard />}
      {user.role === 'ADMIN' &&
        (adminView === 'admin' ? <AdminDashboard /> : <AgentDashboard />)}
    </>
  )
}

export default function App() {
  return (
    <AuthProvider>
      <WorkspaceRouter />
    </AuthProvider>
  )
}
