// Shared by maps and their counters. A zero on just one axis is valid.
export const located = row => Number.isFinite(row.latitude) && Number.isFinite(row.longitude) &&
  Math.abs(row.latitude) <= 90 && Math.abs(row.longitude) <= 180 &&
  (row.latitude !== 0 || row.longitude !== 0)
