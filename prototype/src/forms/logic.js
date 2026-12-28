import { info, id } from './builderModel.js'

export const filled = (a) =>
  a != null && (typeof a === 'string' ? !!a.trim() : typeof a === 'object' ? Object.keys(a).length > 0 : true)

function matches(r, answers, active) {
  if (!r) return false
  if (r.rules) return r.rules[r.mode === 'and' ? 'every' : 'some']((c) => matches(c, answers, active))
  if (!active.has(r.id)) return false
  const a = answers[r.id],
    v = r.value
  if (!filled(a)) return r.op === 'blank'
  const list = Array.isArray(a) ? a : [a],
    eq = list.includes(v) || (typeof a === 'number' && a === Number(v))
  const contains = Array.isArray(a) ? eq : String(a).toLowerCase().includes(String(v).toLowerCase())
  switch (r.op) {
    case 'any':
      return v.some((x) => list.includes(x))
    case 'all':
      return v.every((x) => list.includes(x))
    case 'contains':
      return contains
    case 'notContains':
      return !contains
    case 'answered':
      return true
    case 'includes':
    case 'eq':
      return eq
    case 'ne':
      return !eq
    case 'gt':
      return a > Number(v)
    case 'gte':
      return a >= Number(v)
    case 'lt':
      return a < Number(v)
    case 'lte':
      return a <= Number(v)
    case 'between':
      return a >= Number(v) && a <= Number(r.value2)
    default:
      return false
  }
}

function calculate(q, answers) {
  const operands = q.operands.map((i) => answers[i])
  if (!operands.length || !operands.every(Number.isFinite)) return null
  const n = operands.reduce((a, b) =>
    q.operation === 'product' ? a * b : q.operation === 'difference' ? a - b : a + b,
  )
  return +(q.operation === 'average' ? n / operands.length : n).toFixed(6)
}

function issue(q, v, answers) {
  if (q.type === 'repeat') {
    const expected = q.countFrom ? (answers[q.countFrom] ?? 0) : null
    if (expected != null && (expected < (q.min ?? 0) || expected > (q.max ?? 10)))
      return 'Enter a quantity from ' + (q.min ?? 0) + ' to ' + (q.max ?? 10)
    if (expected === 0 && answers[q.countFrom] === 0) return ''
    if (v?.some((row) => q.fields.some((field) => issue(field, row.answers[field.id], row.answers))))
      return 'Complete the required fields'
  }
  if (!filled(v)) return q.required ? 'Required' : ''
  if (q.type === 'matrix' && Object.keys(v).length !== q.rows.length) return 'Rate every row'
  if (q.type === 'ranking' && v.length !== q.options.length) return 'Rank every choice'
  const n = q.type === 'measurement' ? v.value : v
  const lo = q.min ?? (q.type === 'percent' ? 0 : undefined),
    hi = q.max ?? (q.type === 'percent' ? 100 : undefined)
  if (typeof n === 'number' && (n < lo || n > hi || Math.abs(n) > 1e12)) return 'Check the allowed range'
  return ''
}

export const newRow = () => ({ id: id(), answers: {}, notes: {} })
export function evaluate(doc, data) {
  const active = new Set(),
    answers = {},
    notes = {},
    sections = [],
    issues = {},
    applicable = []
  const hit = (r) => matches(r, answers, active)
  const hidden = (q) => (q.when && !hit(q.when)) || hit(q.hideWhen)
  let jump,
    lost = false,
    total = 0,
    done = 0
  for (const s of doc.sections) {
    if (jump && jump !== s.id) continue
    jump = null
    if (hidden(s)) continue
    const questions = []
    for (const source of s.questions) {
      if (hidden(source)) continue
      if (source.type === 'repeat' && source.countFrom && !filled(answers[source.countFrom])) continue
      if (source.type === 'calculated' && source.operands.some((i) => !active.has(i))) continue
      const q = { ...source, required: source.required || hit(source.requireWhen) }
      questions.push(q)
      if (info(q)) continue
      const i = q.id
      let v = data.answers?.[i]
      if (q.type === 'calculated') v = calculate(q, answers)
      if (q.type === 'repeat') {
        const rows = v || []
        const count = Math.max(
          0,
          Math.min(
            50,
            q.max ?? 10,
            q.countFrom ? (answers[q.countFrom] ?? 0) : Math.max(q.min ?? 0, rows.length),
          ),
        )
        if (
          rows
            .slice(count)
            .some((r) => [...Object.values(r.answers), ...Object.values(r.notes || {})].some(filled))
        )
          lost = true
        v = Array.from({ length: count }, (_, index) => rows[index] || newRow())
      }
      if (v != null) answers[i] = v
      if (data.notes?.[i]) notes[i] = data.notes[i]
      active.add(i)
      q.noteRequired = hit(q.noteWhen)
      const error = issue(q, v, answers) || (q.noteRequired && !filled(notes[i]) ? 'A note is required' : '')
      if (error) issues[i] = error
      if (q.required || q.noteRequired) {
        total++
        if (!error) done++
      }
      applicable.push(i)
      if (hit(q.endWhen)) {
        jump = true
        break
      }
      if (hit(q.jump?.when)) {
        jump = q.jump.to
        break
      }
    }
    if (questions.length) sections.push({ ...s, questions })
  }
  if (
    [data.answers, data.notes].some((source) =>
      Object.entries(source || {}).some(([i, v]) => !active.has(i) && filled(v)),
    )
  )
    lost = true
  return { answers, notes, sections, issues, total, done, lost, applicable }
}

export function ordered(doc, seed) {
  // Only reorder independent questions. Keep all conditional paths in author order.
  let n = Array.from(String(seed)).reduce((n, c) => (Math.imul(n, 31) + c.charCodeAt(0)) | 0, 1)
  function shuffled(values) {
    const array = values.slice()
    for (let i = array.length - 1; i > 0; i--) {
      n = (Math.imul(n, 1664525) + 1013904223) >>> 0
      const at = n % (i + 1)
      ;[array[i], array[at]] = [array[at], array[i]]
    }
    return array
  }
  return {
    ...doc,
    sections: doc.sections.map((s) => {
      let questions = s.questions
      if (
        doc.shuffleQuestions &&
        !questions.some(
          (q) =>
            info(q) ||
            q.when ||
            q.hideWhen ||
            q.requireWhen ||
            q.noteWhen ||
            q.endWhen ||
            q.jump ||
            q.countFrom ||
            q.operands,
        )
      )
        questions = shuffled(questions)
      if (doc.shuffleAnswers)
        questions = questions.map((q) => (q.options ? { ...q, options: shuffled(q.options) } : q))
      return { ...s, questions }
    }),
  }
}
