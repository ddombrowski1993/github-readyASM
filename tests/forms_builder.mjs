import test from 'node:test'
import assert from 'node:assert/strict'
import { webcrypto } from 'node:crypto'
import {
  section,
  question,
  match,
  dependencyError,
  descendants,
  duplicate,
} from '../prototype/src/forms/builderModel.js'

if (!globalThis.crypto) globalThis.crypto = webcrypto

test('Every ready-made questionnaire can be independently duplicated', async () => {
  const { templates } = await import('../prototype/src/forms/templates.js')
  assert.equal(templates.length, 9)
  for (const { sections } of templates) {
    assert.equal(dependencyError(sections), undefined)
    for (const [index, s] of sections.entries()) {
      const before = structuredClone(s)
      const copy = duplicate(s.questions, s)
      assert.equal(
        dependencyError([...sections.slice(0, index + 1), copy, ...sections.slice(index + 1)]),
        undefined,
      )
      assert.notEqual(copy.id, s.id)
      assert.notEqual(copy.questions[0].id, s.questions[0].id)
      copy.questions[0].text = 'Edited'
      assert.deepEqual(s, before)
    }
  }
})
test('Copying preserves external answer IDs when a turnover choice ID recurs', () => {
  const item = (id, when) =>
    question('choice', id, {
      id,
      when,
      options: [
        { id: 'o0', label: 'Yes' },
        { id: 'o1', label: 'No' },
      ],
    })
  const one = item('1'),
    two = item('2', match(one)),
    three = item('3', match(two, 1))
  const other = item('4')
  const list = [one, two, three, other]
  const branch = descendants(list, two)
  assert.deepEqual(branch, [two, three])
  const [a, b] = duplicate(branch)
  assert.deepEqual(a.when, two.when)
  assert.deepEqual(b.when, match(a, 1))
  assert.notEqual(b.when.value, 'o1')
  assert.equal(dependencyError([section('Copy', ...list, a, b)]), undefined)
})
test('Reordering, retirement and shared destinations preserve dependency checks', () => {
  const first = question('multi', 'First'),
    second = question('text', 'Second', {
      when: { mode: 'or', rules: [match(first), match(first, 1)] },
    })
  assert.deepEqual(descendants([first, second], first), [first, second])
  assert.ok(dependencyError([section('Visit', second, first)]))
  assert.ok(dependencyError([section('Visit', second)]))
  assert.ok(dependencyError([section('Visit', { ...first, options: first.options.slice(0, 1) }, second)]))
  const last = section('Wrap up', question())
  first.jump = { to: last.id, when: match(first) }
  assert.equal(dependencyError([section('Visit', first, second), last]), undefined)
  assert.ok(dependencyError([last, section('Visit', first, second)]))
})
