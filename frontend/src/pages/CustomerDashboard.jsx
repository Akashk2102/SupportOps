import React, { useEffect, useState } from 'react'
import { Badge } from '../components/Badge'
import { api } from '../services/api'

export function CustomerDashboard() {
  const [tickets, setTickets] = useState([])
  const [categories, setCategories] = useState([])
  const [selectedId, setSelectedId] = useState(null)
  const [detail, setDetail] = useState(null)
  const [showNewForm, setShowNewForm] = useState(false)

  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [categoryId, setCategoryId] = useState('')
  const [priority, setPriority] = useState('MEDIUM')
  const [replyBody, setReplyBody] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const loadTickets = async () => {
    try {
      const data = await api.listTickets({ page_size: 50 })
      setTickets(data.items)
      if (!selectedId && data.items.length > 0) {
        setSelectedId(data.items[0].id)
      }
    } catch (err) {
      setError(err.message)
    }
  }

  const loadDetail = async (id) => {
    if (!id) return
    try {
      const d = await api.getTicketDetail(id)
      setDetail(d)
    } catch (err) {
      setError(err.message)
    }
  }

  useEffect(() => {
    loadTickets()
    api.listCategories().then(setCategories).catch(() => {})
  }, [])

  useEffect(() => {
    loadDetail(selectedId)
  }, [selectedId])

  const handleCreateTicket = async (e) => {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      const created = await api.createTicket({
        title,
        description,
        category_id: categoryId || null,
        priority,
      })
      setTitle('')
      setDescription('')
      setCategoryId('')
      setShowNewForm(false)
      await loadTickets()
      setSelectedId(created.id)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const handleReply = async (e) => {
    e.preventDefault()
    if (!replyBody.trim() || !detail) return
    setError('')
    setBusy(true)
    try {
      await api.postMessage(detail.id, { body: replyBody, is_internal: false })
      setReplyBody('')
      await loadDetail(detail.id)
      await loadTickets()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="container">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
        <div>
          <h2 style={{ margin: 0 }}>My Support Tickets</h2>
          <p style={{ margin: 0, color: 'var(--text-muted)', fontSize: '0.9rem' }}>
            Submit issues, track progress, and reply to our support team
          </p>
        </div>
        <button className="btn btn-primary" onClick={() => setShowNewForm(!showNewForm)}>
          {showNewForm ? 'Close Form' : '+ Submit Ticket'}
        </button>
      </div>

      {error && <div className="error-banner">{error}</div>}

      {showNewForm && (
        <div className="card" style={{ marginBottom: 18 }}>
          <h3 style={{ marginTop: 0 }}>Create Support Ticket</h3>
          <form onSubmit={handleCreateTicket}>
            <div className="form-group">
              <label className="label">Subject</label>
              <input
                className="input"
                required
                minLength={3}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Brief summary of your issue"
              />
            </div>

            <div className="grid-2">
              <div className="form-group">
                <label className="label">Category (Optional — AI auto-classifies if left blank)</label>
                <select className="select" value={categoryId} onChange={(e) => setCategoryId(e.target.value)}>
                  <option value="">Auto-detect via AI</option>
                  {categories.map((c) => (
                    <option key={c.id} value={c.id}>{c.name}</option>
                  ))}
                </select>
              </div>
              <div className="form-group">
                <label className="label">Urgency</label>
                <select className="select" value={priority} onChange={(e) => setPriority(e.target.value)}>
                  <option value="LOW">Low</option>
                  <option value="MEDIUM">Medium</option>
                  <option value="HIGH">High</option>
                  <option value="URGENT">Urgent</option>
                </select>
              </div>
            </div>

            <div className="form-group">
              <label className="label">Description</label>
              <textarea
                className="textarea"
                required
                minLength={10}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Describe what happened, error messages, and steps to reproduce..."
              />
            </div>

            <button className="btn btn-primary" disabled={busy}>
              {busy ? 'Submitting...' : 'Submit Ticket'}
            </button>
          </form>
        </div>
      )}

      <div className="split-workspace">
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Tickets ({tickets.length})</h3>
          {tickets.length === 0 ? (
            <p style={{ color: 'var(--text-muted)' }}>No tickets submitted yet.</p>
          ) : (
            tickets.map((t) => (
              <div
                key={t.id}
                className={`ticket-list-item ${selectedId === t.id ? 'selected' : ''}`}
                onClick={() => setSelectedId(t.id)}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4 }}>
                  <strong>{t.ticket_number}</strong>
                  <Badge value={t.status} />
                </div>
                <div style={{ fontWeight: 500, marginBottom: 6 }}>{t.title}</div>
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  <Badge value={t.priority} />
                  {t.category && <span className="badge badge-gray">{t.category.name}</span>}
                </div>
              </div>
            ))
          )}
        </div>

        <div className="card">
          {!detail ? (
            <p style={{ color: 'var(--text-muted)' }}>Select a ticket to view conversation history.</p>
          ) : (
            <>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'start', gap: 12 }}>
                <div>
                  <span style={{ color: 'var(--text-muted)', fontSize: '0.85rem' }}>
                    {detail.ticket_number}
                  </span>
                  <h3 style={{ margin: '4px 0 8px' }}>{detail.title}</h3>
                </div>
                <div style={{ display: 'flex', gap: 8 }}>
                  <Badge value={detail.priority} />
                  <Badge value={detail.status} />
                </div>
              </div>

              <div className="message-bubble" style={{ background: '#fff' }}>
                <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: 4 }}>
                  Original Request • {new Date(detail.created_at).toLocaleString()}
                </div>
                <div style={{ whiteSpace: 'pre-wrap' }}>{detail.description}</div>
              </div>

              <h4>Conversation History</h4>
              {detail.messages.length === 0 ? (
                <p style={{ color: 'var(--text-muted)', fontSize: '0.9rem' }}>
                  No replies yet. A support agent will respond shortly.
                </p>
              ) : (
                detail.messages.map((m) => (
                  <div key={m.id} className="message-bubble">
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: 4 }}>
                      <span>
                        <strong>{m.sender_name || 'Support'}</strong> ({m.sender_role})
                      </span>
                      <span>{new Date(m.created_at).toLocaleString()}</span>
                    </div>
                    <div style={{ whiteSpace: 'pre-wrap' }}>{m.body}</div>
                  </div>
                ))
              )}

              {detail.status !== 'CLOSED' ? (
                <form onSubmit={handleReply} style={{ marginTop: 16 }}>
                  <div className="form-group">
                    <label className="label">Add Reply</label>
                    <textarea
                      className="textarea"
                      required
                      value={replyBody}
                      onChange={(e) => setReplyBody(e.target.value)}
                      placeholder="Write a follow-up message..."
                    />
                  </div>
                  <button className="btn btn-primary" disabled={busy}>
                    Send Reply
                  </button>
                </form>
              ) : (
                <div className="info-banner" style={{ marginTop: 16 }}>
                  This ticket is closed. Please submit a new ticket if you need further assistance.
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  )
}
