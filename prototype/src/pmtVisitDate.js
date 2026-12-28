export function currentMonth() {
  const now = new Date()
  return now.getFullYear() + '-' + String(now.getMonth() + 1).padStart(2, '0')
}

export function visitDate(row, field = 'schedule_date') {
  return row[field]?.slice(0, row.month_only ? 7 : 10)
}

export function rebuildDates(row) {
  return { ...row, was: visitDate(row, 'was'), date: visitDate(row, 'date') }
}
