import React, { useEffect, useState } from 'react'
import { Badge } from '../components/Badge'
import { api } from '../services/api'

export function AgentDashboard() {
  const [tickets, setTickets] = useState([])
  const [agents, setAgents] = useState([])
  const [selectedId, setSelectedId] = useState(null)
  const [detail, setDetail] = useState(null)
  const [suggestions, setSuggestions] = useState([])

  // Filters
  const [q, setQ] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [priorityFilter, setPriorityFilter] = useState('')
  const [assignedToMe, setAssignedToMe] = useState(false)
  const [unassignedOnly, setUnassignedOnly] = useState(false)

  // Reply & HITL state
  const [replyBody, setReplyBody] = useState('')
  const [isInternal, setIsInternal] = useState(false)
  const [draftEdits, setDraftEdits] = useState({})
  const [rejectReasons, setRejectReasons] = useState({})
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)

  const loadTickets = async () => {
    try {
      const res = await api.listTickets({
        q,
        status: statusFilter,
        priority: priorityFilter,
        assigned_to_me: assignedToMe,
        unassigned_only: unassignedOnly,
        page_size: 50,
      })
      setTickets(res.items)
      if (res.items.length > 0 && (!selectedId || !res.items.some((t) => t.id === selectedId))) {
        setSelectedId(res.items[0].id)
      }
    } catch (err) {
      setError(err.message)
    }
  }

  const loadSelectedTicket = async (id) => {
    if (!id) return
    try {
      const [d, s] = await Promise.all([api.getTicketDetail(id), api.getSuggestions(id)])
      setDetail(d)
      setSuggestions(s)
      const initialEdits = {}
      s.forEach((item) => {
        initialEdits[item.id] = item.edited_response || item.suggested_response
      })
      setDraftEdits(initialEdits)
    } catch (err) {
      setError(err.message)
    }
  }

  useEffect(() => {
    api.listAgents().then(setAgents).catch(() => {})
  }, [])

  useEffect(() => {
    loadTickets()
  }, [statusFilter, priorityFilter, assignedToMe, unassignedOnly])

  useEffect(() => {
    loadSelectedTicket(selectedId)
  }, [selectedId])

  const handleSearch = (e) => {
    e.preventDefault()
    loadTickets()
  }

  const handleUpdateField = async (patch) => {
    if (!detail) return
    setError('')
    setNotice('')
    try {
      await api.updateTicket(detail.id, patch)
      await loadSelectedTicket(detail.id)
      await loadTickets()
      setNotice('Ticket updated.')
    } catch (err) {
      setError(err.message)
    }
  }

  const handleAssign = async (agentId) => {
    if (!detail) return
    setError('')
    setNotice('')
    try {
      await api.assignTicket(detail.id, agentId || null)
      await loadSelectedTicket(detail.id)
      await loadTickets()
      setNotice('Ticket assignment updated.')
    } catch (err) {
      setError(err.message)
    }
  }

  const handleSendMessage = async (e) => {
    e.preventDefault()
    if (!detail || !replyBody.trim()) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await api.postMessage(detail.id, { body: replyBody, is_internal: isInternal })
      setReplyBody('')
      setIsInternal(false)
      await loadSelectedTicket(detail.id)
      await loadTickets()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const handleApprove = async (suggestion) => {
    if (!detail) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      const editedText = draftEdits[suggestion.id]
      const res = await api.approveSuggestion(detail.id, suggestion.id, {
        edited_response:
          editedText && editedText.trim() !== suggestion.suggested_response.trim()
            ? editedText
            : null,
      })
      setNotice(
        res.suggestion.status === 'EDITED_AND_APPROVED'
          ? 'Edited AI response approved and sent to customer.'
          : 'AI response approved and sent to customer.'
      )
      await loadSelectedTicket(detail.id)
      await loadTickets()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const handleReject = async (suggestionId) => {
    if (!detail) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await api.rejectSuggestion(detail.id, suggestionId, {
        rejection_reason: rejectReasons[suggestionId] || 'Rejected by support agent',
      })
      setNotice('AI suggestion rejected. No message was sent to the customer.')
      await loadSelectedTicket(detail.id)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const handleReprocessAI = async () => {
    if (!detail) return
    setBusy(true)
    setError('')
    setNotice('')
    try {
      await api.reprocessAI(detail.id)
      setNotice('Ticket queued for AI reprocessing.')
      await loadSelectedTicket(detail.id)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="container">
      <div className="card" style={{ marginBottom: 16 }}>
        <form onSubmit={handleSearch} style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
          <input
            className="input"
            style={{ flex: '1 1 220px' }}
            placeholder="Search ticket #, title, or description..."
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          <select
            className="select"
            style={{ width: 160 }}
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
          >
            <option value="">All Statuses</option>
            <option value="OPEN">Open</option>
            <option value="IN_PROGRESS">In Progress</option>
            <option value="WAITING_CUSTOMER">Waiting Customer</option>
            <option value="RESOLVED">Resolved</option>
            <option value="CLOSED">Closed</option>
          </select>
          <select
            className="select"
            style={{ width: 150 }}
            value={priorityFilter}
            onChange={(e) => setPriorityFilter(e.target.value)}
          >
            <option value="">All Priorities</option>
            <option value="URGENT">Urgent</option>
            <option value="HIGH">High</option>
            <option value="MEDIUM">Medium</option>
            <option value="LOW">Low</option>
          </select>
          <label style={{ display: 'flex', alignItems: 'center', gap: 5, fontSize: '0.9rem' }}>
            <input
              type="checkbox"
              checked={assignedToMe}
              onChange={(e) => {
                setAssignedToMe(e.target.checked)
                if (e.target.checked) setUnassignedOnly(false)
              }}
            />
            Mine
          </label>
          <label style={{ display: 'flex', alignItems: 'center', gap: 5, fontSize: '0.9rem' }}>
            <input
              type="checkbox"
              checked={unassignedOnly}
              onChange={(e) => {
                setUnassignedOnly(e.target.checked)
                if (e.target.checked) setAssignedToMe(false)
              }}
            />
            Unassigned
          </label>
          <button className="btn btn-primary btn-sm" type="submit">Search</button>
          <button className="btn btn-sm" type="button" onClick={loadTickets}>Refresh</button>
        </form>
      </div>

      {error && <div className="error-banner">{error}</div>}
      {notice && <div className="info-banner">{notice}</div>}

      <div className="split-workspace">
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Queue ({tickets.length})</h3>
          {tickets.length === 0 ? (
            <p style={{ color: 'var(--text-muted)' }}>No matching tickets.</p>
          ) : (
            tickets.map((t) => (
              <div
                key={t.id}
                className={`ticket-list-item ${selectedId === t.id ? 'selected' : ''}`}
                onClick={() => setSelectedId(t.id)}
              >
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4 }}>
                  <strong>{t.ticket_number}</strong>
                  <Badge value={t.priority} />
                </div>
                <div style={{ fontWeight: 500, marginBottom: 6 }}>{t.title}</div>
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  <Badge value={t.status} />
                  <Badge value={t.ai_processing_status} />
                </div>
                <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', marginTop: 6 }}>
                  {t.customer?.full_name || 'Customer'} • {t.assigned_agent ? t.assigned_agent.full_name : 'Unassigned'}
                </div>
              </div>
            ))
          )}
        </div>

        {!detail ? (
          <div className="card">
            <p style={{ color: 'var(--text-muted)' }}>Select a ticket from the queue to triage.</p>
          </div>
        ) : (
          <div className="agent-detail-grid">
            {/* Ticket & Conversation Column */}
            <div className="card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'start', gap: 10 }}>
                <div>
                  <span style={{ fontSize: '0.85rem', color: 'var(--text-muted)' }}>
                    {detail.ticket_number} • Customer: {detail.customer?.full_name} ({detail.customer?.email})
                  </span>
                  <h3 style={{ margin: '4px 0 8px' }}>{detail.title}</h3>
                </div>
                <Badge value={detail.status} />
              </div>

              <div className="grid-2" style={{ marginBottom: 14, background: 'var(--surface-alt)', padding: 10, borderRadius: 8 }}>
                <div>
                  <label className="label">Status</label>
                  <select
                    className="select"
                    value={detail.status}
                    onChange={(e) => handleUpdateField({ status: e.target.value })}
                  >
                    <option value="OPEN">OPEN</option>
                    <option value="IN_PROGRESS">IN_PROGRESS</option>
                    <option value="WAITING_CUSTOMER">WAITING_CUSTOMER</option>
                    <option value="RESOLVED">RESOLVED</option>
                    <option value="CLOSED">CLOSED</option>
                  </select>
                </div>
                <div>
                  <label className="label">Priority</label>
                  <select
                    className="select"
                    value={detail.priority}
                    onChange={(e) => handleUpdateField({ priority: e.target.value })}
                  >
                    <option value="LOW">LOW</option>
                    <option value="MEDIUM">MEDIUM</option>
                    <option value="HIGH">HIGH</option>
                    <option value="URGENT">URGENT</option>
                  </select>
                </div>
                <div style={{ gridColumn: '1 / -1' }}>
                  <label className="label">Assigned Agent</label>
                  <select
                    className="select"
                    value={detail.assigned_agent_id || ''}
                    onChange={(e) => handleAssign(e.target.value)}
                  >
                    <option value="">Unassigned</option>
                    {agents.map((a) => (
                      <option key={a.id} value={a.id}>
                        {a.full_name} {a.team ? `(${a.team})` : ''}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="message-bubble" style={{ background: '#fff' }}>
                <div style={{ fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: 4 }}>
                  Ticket Description • {new Date(detail.created_at).toLocaleString()}
                </div>
                <div style={{ whiteSpace: 'pre-wrap' }}>{detail.description}</div>
              </div>

              <h4>Conversation Thread</h4>
              {detail.messages.map((m) => (
                <div
                  key={m.id}
                  className={`message-bubble ${m.is_internal ? 'internal' : m.is_ai_generated ? 'ai-approved' : ''}`}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.8rem', color: 'var(--text-muted)', marginBottom: 4 }}>
                    <span>
                      <strong>{m.sender_name || m.sender_role}</strong>{' '}
                      {m.is_internal && <span className="badge badge-yellow">Internal Note</span>}
                      {m.is_ai_generated && <span className="badge badge-purple">AI Draft • Approved</span>}
                    </span>
                    <span>{new Date(m.created_at).toLocaleString()}</span>
                  </div>
                  <div style={{ whiteSpace: 'pre-wrap' }}>{m.body}</div>
                </div>
              ))}

              {detail.status !== 'CLOSED' && (
                <form onSubmit={handleSendMessage} style={{ marginTop: 14 }}>
                  <div className="form-group">
                    <label className="label">Manual Reply / Internal Note</label>
                    <textarea
                      className="textarea"
                      required
                      value={replyBody}
                      onChange={(e) => setReplyBody(e.target.value)}
                      placeholder={isInternal ? 'Write an internal note (hidden from customer)...' : 'Write a direct reply to the customer...'}
                    />
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: '0.9rem' }}>
                      <input
                        type="checkbox"
                        checked={isInternal}
                        onChange={(e) => setIsInternal(e.target.checked)}
                      />
                      Internal Note (agents only)
                    </label>
                    <button className="btn btn-primary" disabled={busy}>
                      {isInternal ? 'Save Internal Note' : 'Send Reply'}
                    </button>
                  </div>
                </form>
              )}
            </div>

            {/* AI Copilot & Human Approval Column */}
            <div className="card">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
                <h3 style={{ margin: 0 }}>AI Triage & Copilot</h3>
                <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                  <Badge value={detail.ai_processing_status} />
                  <button className="btn btn-sm" onClick={handleReprocessAI} disabled={busy}>
                    Re-run AI
                  </button>
                </div>
              </div>

              {suggestions.length === 0 ? (
                <p style={{ color: 'var(--text-muted)', fontSize: '0.9rem' }}>
                  No AI suggestions generated yet. Status: {detail.ai_processing_status}.
                </p>
              ) : (
                suggestions.map((s) => (
                  <div
                    key={s.id}
                    style={{
                      border: '1px solid var(--border)',
                      borderRadius: 8,
                      padding: 12,
                      marginBottom: 12,
                      background: 'var(--surface-alt)',
                    }}
                  >
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
                      <Badge value={s.status} />
                      <span style={{ fontSize: '0.8rem', color: 'var(--text-muted)' }}>
                        Confidence: {Math.round(s.confidence_score * 100)}% • {s.model_name}
                      </span>
                    </div>

                    <div style={{ fontSize: '0.88rem', marginBottom: 8 }}>
                      <div><strong>Predicted Category:</strong> {s.predicted_category}</div>
                      <div><strong>Predicted Priority:</strong> <Badge value={s.predicted_priority} /></div>
                      <div><strong>Suggested Routing:</strong> {s.suggested_routing}</div>
                      <div style={{ marginTop: 6 }}><strong>Summary:</strong> {s.summary}</div>
                    </div>

                    {s.retrieved_sources?.length > 0 && (
                      <div style={{ marginBottom: 10 }}>
                        <strong style={{ fontSize: '0.82rem' }}>Retrieved Knowledge Base:</strong>
                        {s.retrieved_sources.map((src, idx) => (
                          <div key={idx} style={{ fontSize: '0.8rem', padding: 6, background: '#fff', borderRadius: 6, border: '1px solid var(--border)', marginTop: 4 }}>
                            <strong>{src.title}</strong> ({Math.round(src.score * 100)}%)
                            <div style={{ color: 'var(--text-muted)' }}>{src.snippet}</div>
                          </div>
                        ))}
                      </div>
                    )}

                    <div className="form-group" style={{ marginBottom: 10 }}>
                      <label className="label">Suggested Customer Response (Review / Edit Before Sending)</label>
                      <textarea
                        className="textarea"
                        style={{ minHeight: 130 }}
                        disabled={s.status !== 'PENDING_APPROVAL'}
                        value={draftEdits[s.id] ?? s.suggested_response}
                        onChange={(e) => setDraftEdits({ ...draftEdits, [s.id]: e.target.value })}
                      />
                    </div>

                    {s.status === 'PENDING_APPROVAL' ? (
                      <>
                        <div className="form-group" style={{ marginBottom: 8 }}>
                          <input
                            className="input"
                            placeholder="Optional rejection reason..."
                            value={rejectReasons[s.id] || ''}
                            onChange={(e) => setRejectReasons({ ...rejectReasons, [s.id]: e.target.value })}
                          />
                        </div>
                        <div style={{ display: 'flex', gap: 8 }}>
                          <button
                            className="btn btn-success btn-sm"
                            style={{ flex: 1 }}
                            disabled={busy}
                            onClick={() => handleApprove(s)}
                          >
                            Approve & Send
                          </button>
                          <button
                            className="btn btn-danger btn-sm"
                            disabled={busy}
                            onClick={() => handleReject(s.id)}
                          >
                            Reject
                          </button>
                        </div>
                      </>
                    ) : (
                      <div style={{ fontSize: '0.82rem', color: 'var(--text-muted)' }}>
                        Reviewed at {s.reviewed_at ? new Date(s.reviewed_at).toLocaleString() : 'N/A'}
                        {s.rejection_reason && <div>Reason: {s.rejection_reason}</div>}
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
