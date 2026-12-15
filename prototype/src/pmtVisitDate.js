export function visitDate(row, field = 'schedule_date') {
  return row[field]?.slice(0, row.month_only ? 7 : 10)
}
