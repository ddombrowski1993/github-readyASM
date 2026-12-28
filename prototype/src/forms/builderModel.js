// Ordered flat storage keeps the published document identical in list and tree views.
export const kinds = {
  Everyday: {
    yesno: 'Yes / No',
    yesna: 'Yes / No / N/A',
    truefalse: 'True / False',
    choice: 'Single choice',
    multi: 'Multiple choice',
    dropdown: 'Dropdown',
    text: 'Short text',
    long: 'Long text',
    number: 'Number',
    date: 'Date',
    time: 'Time',
    datetime: 'Date and time',
    rating: 'Rating',
    passfail: 'Pass / Fail',
    ack: 'Acknowledgment',
  },
  Advanced: {
    stars: 'Star rating',
    scale: 'Numeric scale',
    satisfaction: 'Satisfaction',
    ranking: 'Ranking',
    matrix: 'Evaluation grid',
    quantity: 'Quantity',
    percent: 'Percentage',
    measurement: 'Measurement',
    photo: 'Photo',
    file: 'File',
    repeat: 'Repeating group',
    calculated: 'Calculated value',
  },
  'Field Planner': {
    store: 'Store',
    storeNumber: 'Store number',
    address: 'Store address',
    technician: 'Technician',
    employee: 'Employee',
    team: 'Team',
    asm: 'ASM',
    service: 'Service category',
    equipment: 'Equipment category',
    area: 'Geographic area',
    vendor: 'Vendor',
  },
  Information: {
    heading: 'Heading',
    instruction: 'Instructions',
    image: 'Image',
    divider: 'Divider',
    notice: 'Notice',
  },
}
export const labels = Object.assign({}, ...Object.values(kinds))
export const info = (q) => Object.hasOwn(kinds.Information, q.type)
export const fieldType = (q) => Object.hasOwn(kinds['Field Planner'], q.type)
export const selectable = (q) =>
  Boolean(q.options?.length && !['ranking', 'matrix'].includes(q.type) && !fieldType(q))
export const numeric = (q) => ['number', 'quantity', 'scale', 'percent', 'stars', 'rating'].includes(q.type)
export const id = () =>
  'f' + Array.from(crypto.getRandomValues(new Uint32Array(3)), (x) => x.toString(36)).join('')
export const choice = (label) => ({ id: id(), label })
const defaults = {
  yesno: ['Yes', 'No'],
  yesna: ['Yes', 'No', 'Not Applicable'],
  passfail: ['Pass', 'Fail'],
  truefalse: ['True', 'False'],
  choice: ['Option 1', 'Option 2'],
  multi: ['Option 1', 'Option 2'],
  dropdown: ['Option 1', 'Option 2'],
  satisfaction: ['Very dissatisfied', 'Dissatisfied', 'Neutral', 'Satisfied', 'Very satisfied'],
  ack: ['I acknowledge'],
  ranking: ['Option 1', 'Option 2', 'Option 3'],
  matrix: ['Poor', 'Fair', 'Good'],
}
export function question(type = 'yesno', text = '', extra = {}) {
  const q = { id: id(), type, text, required: !info({ type }) && type !== 'calculated' }
  if (defaults[type]) q.options = defaults[type].map(choice)
  if (type === 'yesna') q.options[2].exclude = true
  if (type === 'matrix') q.rows = ['Item 1', 'Item 2']
  if (type === 'measurement') q.units = ['ft', 'm']
  if (type === 'repeat') Object.assign(q, { min: 1, max: 10, fields: [question('text', 'Item name')] })
  if (type === 'calculated') Object.assign(q, { operation: 'sum', operands: [] })
  return { ...q, ...extra }
}
export const section = (title = 'New section', ...questions) => ({ id: id(), title, questions })
export const match = (q, i = 0) => ({
  id: q.id,
  op: q.type === 'multi' ? 'includes' : 'eq',
  value: q.options[i].id,
})
export const tests = (rule) => (rule?.rules ? rule.rules.flatMap(tests) : rule ? [rule] : [])
export const actions = ['when', 'hideWhen', 'requireWhen', 'noteWhen', 'flagWhen', 'endWhen']
export const parentId = (q) => {
  const ids = tests(q.when).map((r) => r.id)
  return new Set(ids).size === 1 ? ids[0] : null
}
export function descendants(list, q) {
  const ids = new Set([q.id])
  for (const item of list) if (ids.has(parentId(item))) ids.add(item.id)
  return list.filter((item) => ids.has(item.id))
}
export function duplicate(questions, sourceSection) {
  const copy = structuredClone(questions)
  const ids = new Map(copy.map((q) => [q.id, id()]))
  // Choice IDs are scoped to each prompt. Turnover imports may use "o0"
  // in both a branch and its parent, which must stay linked to the original.
  const choices = new Map(copy.map((q) => [q.id, new Map(q.options?.map((o) => [o.id, id()]))]))
  const remap = (x) => ids.get(x) ?? x
  function apply(q) {
    const option = (x) => choices.get(q.id)?.get(x) ?? x
    if (q.correct) q.correct = q.correct.map(option)
    q.options?.forEach((o) => {
      o.id = option(o.id)
    })
    q.id = remap(q.id)
    for (const rule of [...actions.map((k) => q[k]), q.jump?.when]) {
      for (const r of tests(rule)) {
        const options = choices.get(r.id)
        const value = (x) => options?.get(x) ?? x
        if (r.value !== undefined) r.value = Array.isArray(r.value) ? r.value.map(value) : value(r.value)
        r.id = remap(r.id)
      }
    }
    if (q.countFrom) q.countFrom = remap(q.countFrom)
    if (q.operands) q.operands = q.operands.map(remap)
    if (q.fields) q.fields = duplicate(q.fields)
  }
  copy.forEach(apply)
  if (!sourceSection) return copy
  const s = structuredClone(sourceSection)
  return { ...s, id: id(), title: s.title + ' copy', questions: copy }
}

// Check dependencies before any structural change, even if a rule is several groups deep.
export function dependencyError(sections) {
  const seen = new Map()
  for (const [index, s] of sections.entries()) {
    for (const q of [s, ...s.questions]) {
      const name = '“' + (q.text || q.title || 'New question') + '”'
      if (q.jump && !sections.slice(index + 1).some((x) => x.id === q.jump.to))
        return name + ' needs a later destination section.'
      if ([...(q.operands || []), q.countFrom].filter(Boolean).some((x) => !seen.has(x)))
        return name + ' needs its source question earlier in the form.'
      for (const rule of [...actions.map((k) => q[k]), q.jump?.when]) {
        for (const r of tests(rule)) {
          const src =
            seen.get(r.id) ||
            ([q.noteWhen, q.flagWhen, q.endWhen, q.jump?.when].includes(rule) && q.id === r.id && q)
          if (!src)
            return (
              name + ' needs its condition earlier in the form. Move the source first or update the rule.'
            )
          if (
            selectable(src) &&
            !['answered', 'blank'].includes(r.op) &&
            [r.value].flat().some((x) => !src.options.some((o) => o.id === x))
          )
            return name + ' depends on this answer. Change its condition first.'
        }
      }
      if (q !== s) seen.set(q.id, q)
    }
  }
}
