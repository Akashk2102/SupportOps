import React from 'react'

const STATUS_MAP = {
  OPEN: 'badge-blue',
  IN_PROGRESS: 'badge-purple',
  WAITING_CUSTOMER: 'badge-yellow',
  RESOLVED: 'badge-green',
  CLOSED: 'badge-gray',
  LOW: 'badge-gray',
  MEDIUM: 'badge-blue',
  HIGH: 'badge-yellow',
  URGENT: 'badge-red',
  PENDING: 'badge-gray',
  PROCESSING: 'badge-blue',
  COMPLETED: 'badge-green',
  FAILED: 'badge-red',
  PENDING_APPROVAL: 'badge-yellow',
  APPROVED: 'badge-green',
  EDITED_AND_APPROVED: 'badge-purple',
  REJECTED: 'badge-red',
  CUSTOMER: 'badge-blue',
  AGENT: 'badge-purple',
  ADMIN: 'badge-green',
}

export function Badge({ value }) {
  if (!value) return null
  const cls = STATUS_MAP[value] || 'badge-gray'
  return <span className={`badge ${cls}`}>{String(value).replaceAll('_', ' ')}</span>
}
