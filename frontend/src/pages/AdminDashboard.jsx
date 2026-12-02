import React, { useEffect, useState } from 'react'
import { Badge } from '../components/Badge'
import { api } from '../services/api'

export function AdminDashboard() {
  const [analytics, setAnalytics] = useState(null)
  const [queueStats, setQueueStats] = useState(null)
  const [users, setUsers] = useState([])
  const [categories, setCategories] = useState([])
  const [auditLogs, setAuditLogs] = useState([])
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  // New Staff Form
  const [staffName, setStaffName] = useState('')
  const [staffEmail, setStaffEmail] = useState('')
  const [staffPassword, setStaffPassword] = useState('')
  const [staffRole, setStaffRole] = useState('AGENT')
  const [staffTeam, setStaffTeam] = useState('')

  // New Category Form
  const [catName, setCatName] = useState('')
  const [catTeam, setCatTeam] = useState('General Support')
  const [catDesc, setCatDesc] = useState('')

  const loadAll = async () => {
    try {
      const [a, q, u, c, logs] = await Promise.all([
        api.getAnalytics(),
        api.getAIQueue(),
        api.listUsers(),
        api.listCategories(true),
        api.getAuditLogs(25),
      ])
      setAnalytics(a)
      setQueueStats(q)
      setUsers(u)
      setCategories(c)
      setAuditLogs(logs)
    } catch (err) {
      setError(err.message)
    }
  }

  useEffect(() => {
    loadAll()
  }, [])

  const handleCreateStaff = async (e) => {
    e.preventDefault()
    setError('')
    setNotice('')
    try {
      await api.createStaffUser({
        full_name: staffName,
        email: staffEmail,
        password: staffPassword,
        role: staffRole,
        team: staffTeam || null,
      })
      setStaffName('')
      setStaffEmail('')
      setStaffPassword('')
      setStaffTeam('')
      setNotice('Staff account provisioned.')
      await loadAll()
    } catch (err) {
      setError(err.message)
    }
  }

  const handleToggleUser = async (user) => {
    setError('')
    try {
      await api.updateUser(user.id, { is_active: !user.is_active })
      await loadAll()
    } catch (err) {
      setError(err.message)
    }
  }

  const handleCreateCategory = async (e) => {
    e.preventDefault()
    setError('')
    setNotice('')
    try {
      await api.createCategory({
        name: catName,
        default_routing_team: catTeam,
        description: catDesc || null,
      })
      setCatName('')
      setCatDesc('')
      setNotice('Category created.')
      await loadAll()
    } catch (err) {
      setError(err.message)
    }
  }

  const handleToggleCategory = async (cat) => {
    setError('')
    try {
      await api.updateCategory(cat.id, { is_active: !cat.is_active })
      await loadAll()
    } catch (err) {
      setError(err.message)
    }
  }

  return (
    <div className="container">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
        <div>
          <h2 style={{ margin: 0 }}>Admin Operations & AI Telemetry</h2>
          <p style={{ margin: 0, color: 'var(--text-muted)', fontSize: '0.9rem' }}>
            Analytics, Redis worker monitoring, agent provisioning, categories, and audit logs
          </p>
        </div>
        <button className="btn btn-sm" onClick={loadAll}>Refresh Telemetry</button>
      </div>

      {error && <div className="error-banner">{error}</div>}
      {notice && <div className="info-banner">{notice}</div>}

      {/* Analytics & AI Queue Cards */}
      {analytics && queueStats && (
        <div className="grid-4" style={{ marginBottom: 18 }}>
          <div className="card">
            <div style={{ color: 'var(--text-muted)', fontSize: '0.85rem' }}>Total Tickets</div>
            <div style={{ fontSize: '1.8rem', fontWeight: 700 }}>{analytics.total_tickets}</div>
            <div style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>
              Unassigned: {analytics.unassigned_count}
            </div>
          </div>
          <div className="card">
            <div style={{ color: 'var(--text-muted)', fontSize: '0.85rem' }}>Tickets by Status</div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 8 }}>
              {Object.entries(analytics.by_status).map(([k, v]) => (
                <span key={k} className="badge badge-blue">{k}: {v}</span>
              ))}
            </div>
          </div>
          <div className="card">
            <div style={{ color: 'var(--text-muted)', fontSize: '0.85rem' }}>AI HITL Decisions</div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginTop: 8 }}>
              {Object.keys(analytics.ai_suggestion_stats).length === 0 ? (
                <span style={{ color: 'var(--text-muted)', fontSize: '0.85rem' }}>No suggestions yet</span>
              ) : (
                Object.entries(analytics.ai_suggestion_stats).map(([k, v]) => (
                  <span key={k} className="badge badge-purple">{k}: {v}</span>
                ))
              )}
            </div>
          </div>
          <div className="card">
            <div style={{ color: 'var(--text-muted)', fontSize: '0.85rem' }}>Redis AI Queue</div>
            <div style={{ marginTop: 6, fontSize: '0.9rem' }}>
              <div>Status: <strong>{queueStats.queue.redis_connected ? 'Connected' : 'Offline'}</strong></div>
              <div>Queued: <strong>{queueStats.queue.queued}</strong> • Retries: <strong>{queueStats.queue.delayed_retries}</strong></div>
              <div>Dead Letter Queue: <strong>{queueStats.queue.dlq_count}</strong></div>
            </div>
          </div>
        </div>
      )}

      {/* Staff & Category Management */}
      <div className="grid-2" style={{ marginBottom: 18 }}>
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Manage Agents & Staff</h3>
          <form onSubmit={handleCreateStaff} style={{ marginBottom: 16 }}>
            <div className="grid-2">
              <div className="form-group">
                <label className="label">Full Name</label>
                <input className="input" required value={staffName} onChange={(e) => setStaffName(e.target.value)} />
              </div>
              <div className="form-group">
                <label className="label">Email</label>
                <input className="input" type="email" required value={staffEmail} onChange={(e) => setStaffEmail(e.target.value)} />
              </div>
              <div className="form-group">
                <label className="label">Password</label>
                <input className="input" type="password" minLength={8} required value={staffPassword} onChange={(e) => setStaffPassword(e.target.value)} />
              </div>
              <div className="form-group">
                <label className="label">Role & Routing Team</label>
                <div style={{ display: 'flex', gap: 6 }}>
                  <select className="select" value={staffRole} onChange={(e) => setStaffRole(e.target.value)}>
                    <option value="AGENT">AGENT</option>
                    <option value="ADMIN">ADMIN</option>
                  </select>
                  <input className="input" placeholder="Team (e.g. Billing)" value={staffTeam} onChange={(e) => setStaffTeam(e.target.value)} />
                </div>
              </div>
            </div>
            <button className="btn btn-primary btn-sm">Add Staff User</button>
          </form>

          <table className="table">
            <thead>
              <tr>
                <th>Name</th>
                <th>Role</th>
                <th>Team</th>
                <th>Status</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id}>
                  <td>
                    <div>{u.full_name}</div>
                    <div style={{ fontSize: '0.78rem', color: 'var(--text-muted)' }}>{u.email}</div>
                  </td>
                  <td><Badge value={u.role} /></td>
                  <td>{u.team || '—'}</td>
                  <td>{u.is_active ? 'Active' : 'Disabled'}</td>
                  <td>
                    <button className="btn btn-sm" onClick={() => handleToggleUser(u)}>
                      {u.is_active ? 'Disable' : 'Enable'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="card">
          <h3 style={{ marginTop: 0 }}>Manage Categories & Routing</h3>
          <form onSubmit={handleCreateCategory} style={{ marginBottom: 16 }}>
            <div className="grid-2">
              <div className="form-group">
                <label className="label">Category Name</label>
                <input className="input" required value={catName} onChange={(e) => setCatName(e.target.value)} placeholder="e.g. Billing & Refunds" />
              </div>
              <div className="form-group">
                <label className="label">Default Routing Team</label>
                <input className="input" required value={catTeam} onChange={(e) => setCatTeam(e.target.value)} placeholder="e.g. Billing" />
              </div>
            </div>
            <div className="form-group">
              <label className="label">Description</label>
              <input className="input" value={catDesc} onChange={(e) => setCatDesc(e.target.value)} placeholder="Optional scope description" />
            </div>
            <button className="btn btn-primary btn-sm">Add Category</button>
          </form>

          <table className="table">
            <thead>
              <tr>
                <th>Category</th>
                <th>Routing Team</th>
                <th>State</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {categories.map((c) => (
                <tr key={c.id}>
                  <td>{c.name}</td>
                  <td>{c.default_routing_team}</td>
                  <td>{c.is_active ? 'Active' : 'Inactive'}</td>
                  <td>
                    <button className="btn btn-sm" onClick={() => handleToggleCategory(c)}>
                      {c.is_active ? 'Deactivate' : 'Activate'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Audit Logs */}
      <div className="card">
        <h3 style={{ marginTop: 0 }}>Recent Audit Logs</h3>
        <table className="table">
          <thead>
            <tr>
              <th>Timestamp</th>
              <th>Action</th>
              <th>Ticket ID</th>
              <th>New State</th>
            </tr>
          </thead>
          <tbody>
            {auditLogs.map((log) => (
              <tr key={log.id}>
                <td>{new Date(log.created_at).toLocaleString()}</td>
                <td><strong>{log.action}</strong></td>
                <td style={{ fontFamily: 'monospace', fontSize: '0.8rem' }}>{log.ticket_id || '—'}</td>
                <td style={{ fontFamily: 'monospace', fontSize: '0.8rem' }}>
                  {log.new_state ? JSON.stringify(log.new_state) : '—'}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
