import React, { useEffect, useState } from 'react'
import { client } from './client'
export default function Notice({ navigate }) {
  const [data, set] = useState(null)
  useEffect(() => {
    client()('notice')
      .then(set)
      .catch(() => {})
  }, [])
  if (!data || !Object.values(data).some(Boolean)) return null
  const text = [
    data.open && data.open + ' assigned',
    data.soon && data.soon + ' due soon',
    data.overdue && data.overdue + ' overdue',
    data.drafts && data.drafts + ' drafts',
    data.review && data.review + ' for review',
  ].filter(Boolean)
  return (
    <div className="panel">
      <b>Forms & Assessments</b> · {text.join(' · ')}{' '}
      <button
        className="button"
        onClick={() =>
          navigate('Forms & Assessments', '', {
            forms: data.open || data.drafts ? 'Assigned to Me' : 'Results',
          })
        }
      >
        View all
      </button>
    </div>
  )
}
