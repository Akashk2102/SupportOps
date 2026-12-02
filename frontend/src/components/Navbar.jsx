import React from 'react'
import { useAuth } from '../context/AuthContext'
import { Badge } from './Badge'

export function Navbar({ activeView, onChangeView }) {
  const { user, logout } = useAuth()

  return (
    <header className="navbar">
      <div className="navbar-brand">
        <span>SupportOps AI</span>
        {user && <Badge value={user.role} />}
      </div>

      {user && (
        <div className="navbar-actions">
          {user.role === 'ADMIN' && (
            <>
              <button
                className={`tab-btn ${activeView === 'admin' ? 'active' : ''}`}
                onClick={() => onChangeView('admin')}
              >
                Admin Console
              </button>
              <button
                className={`tab-btn ${activeView === 'agent' ? 'active' : ''}`}
                onClick={() => onChangeView('agent')}
              >
                Agent Workspace
              </button>
            </>
          )}
          <span style={{ fontSize: '0.9rem', color: '#cbd5e1' }}>{user.full_name}</span>
          <button className="btn btn-sm" onClick={logout}>
            Sign Out
          </button>
        </div>
      )}
    </header>
  )
}
