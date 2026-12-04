export const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun']
export const trend = [
  { month: 'Jan', scheduled: 130, completed: 106 }, { month: 'Feb', scheduled: 138, completed: 109 },
  { month: 'Mar', scheduled: 145, completed: 131 }, { month: 'Apr', scheduled: 153, completed: 125 },
  { month: 'May', scheduled: 166, completed: 148 }, { month: 'Jun', scheduled: 184, completed: 160 },
]
export const people = [
  { name: 'Olivia Bennett', initials: 'OB', employee: 'T-104', asm: 'Jordan Ellis', rsm: 'Morgan Chen', director: 'Alex Rivera', territory: 'Columbus North', stores: 23, done: 97, open: 7 },
  { name: 'Marcus Reed', initials: 'MR', employee: 'T-108', asm: 'Jordan Ellis', rsm: 'Morgan Chen', director: 'Alex Rivera', territory: 'Dublin & Westerville', stores: 26, done: 105, open: 12 },
  { name: 'Sofia Patel', initials: 'SP', employee: 'T-119', asm: 'Jordan Ellis', rsm: 'Morgan Chen', director: 'Alex Rivera', territory: 'Central Columbus', stores: 29, done: 108, open: 21 },
  { name: 'Noah Williams', initials: 'NW', employee: 'T-126', asm: 'Jordan Ellis', rsm: 'Morgan Chen', director: 'Alex Rivera', territory: 'Lancaster South', stores: 30, done: 96, open: 32 },
  { name: 'Avery Brooks', initials: 'AB', employee: 'T-131', asm: 'Taylor Brooks', rsm: 'Morgan Chen', director: 'Alex Rivera', territory: 'Dayton', stores: 25, done: 95, open: 9 },
  { name: 'Isabel Martin', initials: 'IM', employee: 'T-145', asm: 'Taylor Brooks', rsm: 'Morgan Chen', director: 'Alex Rivera', territory: 'Springfield', stores: 24, done: 87, open: 19 },
  { name: 'Ethan Nguyen', initials: 'EN', employee: 'T-157', asm: 'Sam Parker', rsm: 'Casey Kim', director: 'Riley James', territory: 'Cincinnati East', stores: 27, done: 75, open: 39 },
  { name: 'Maya Thompson', initials: 'MT', employee: 'T-163', asm: 'Sam Parker', rsm: 'Casey Kim', director: 'Riley James', territory: 'Cincinnati West', stores: 30, done: 59, open: 58 },
].map((person, i) => {
  const bean = Math.floor(person.open * .46)
  const cold = Math.floor(person.open * .31)
  const openByType = { 'Bean-to-Cup': bean, Refrigeration: cold, 'Ice machines': person.open - bean - cold }
  const doneByType = { 'Bean-to-Cup': Math.floor(person.done * .5), Refrigeration: Math.floor(person.done * .3) }
  doneByType['Ice machines'] = person.done - doneByType['Bean-to-Cup'] - doneByType.Refrigeration
  return { ...person, openByType, doneByType, color: ['mint', 'blue', 'violet', 'orange'][i % 4] }
})
export const equipment = ['Bean-to-Cup', 'Refrigeration', 'Ice machines']
export const pct = (done, open) => done + open ? Math.round(100 * done / (done + open)) : null
export const total = (rows, key) => rows.reduce((sum, row) => sum + row[key], 0)
export function rollup(rows, key) {
  return [...new Set(rows.map(row => row[key]))].map(name => {
    const group = rows.filter(row => row[key] === name)
    const done = total(group, 'done')
    const open = total(group, 'open')
    return { name, done, open, rate: pct(done, open) }
  }).sort((a, b) => b.rate - a.rate)
}
export const status = rate => rate === null ? { label: 'No data', tone: 'gray' }
  : rate >= 90 ? { label: 'Strong', tone: 'mint' }
    : rate >= 80 ? { label: 'Needs attention', tone: 'yellow' }
      : rate >= 70 ? { label: 'Behind', tone: 'orange' } : { label: 'Critical', tone: 'red' }
export const workOrders = people.flatMap((person, i) => equipment.map((type, j) => ({
  id: 'WO-' + (32010 + i * 10 + j), store: 'Store ' + (4100 + i * 10 + j), type,
  technician: person.name, asm: person.asm, territory: person.territory, open: person.openByType[type],
})))
export const colors = { mint: '#10b981', yellow: '#eab308', orange: '#f97316', red: '#ef4444', gray: '#94a3b8', blue: '#3b82f6', violet: '#8b5cf6' }
