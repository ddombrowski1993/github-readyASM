import React from 'react'
import { trainingLibrary } from '../trainingLibrary'
import { permitted } from '../navigation'
import { useEnabled } from '../availability'
import TrainingVideo from '../TrainingVideo'

// Resolve a catalog number against the current viewer's role and modules.
// Never accept an arbitrary URL or render training on the public entry point.
export default function Lesson({ role, value, change }) {
  const enabled = useEnabled()
  if (!role || role === 'Portal' || !enabled('Help')) return null
  const groups = trainingLibrary((id) => enabled(id) && permitted({ user: { role } }, id), null, '')
  if (change)
    return (
      <label>
        Related training lesson
        <select value={value || ''} onChange={(e) => change(e.target.value)}>
          <option value="">No lesson</option>
          {groups.map((g) => (
            <optgroup key={g.category} label={g.category}>
              {g.lessons.map((v) => (
                <option value={v.number} key={v.number}>
                  {v.number} · {v.title}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
      </label>
    )
  const lesson = groups.flatMap((g) => g.lessons).find((l) => l.number === value)
  return lesson ? <TrainingVideo lesson={lesson} /> : null
}
