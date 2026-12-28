import { question as q, section as s, choice, match } from './builderModel.js'

export const categories = [
  'Blank Form',
  'Survey',
  'Inspection',
  'Checklist',
  'Quiz or Test',
  'Employee Assessment',
]
export function blank(category = categories[0]) {
  const quiz = category === categories[4],
    inspection = category === 'Inspection'
  const type = {
    'Blank Form': 'text',
    Survey: 'choice',
    Inspection: 'yesna',
    Checklist: 'ack',
    'Quiz or Test': 'choice',
    'Employee Assessment': 'rating',
  }[category]
  return {
    category,
    title: '',
    description: '',
    theme: quiz ? 'violet' : inspection ? 'green' : 'blue',
    layout: quiz ? 'question' : inspection ? 'inspection' : 'continuous',
    progress: 'bar',
    ...(quiz ? { passing: 80, release: true } : {}),
    sections: [s('Section 1', q(type))],
  }
}
const doc = (category, title, description, theme, ...sections) => ({
  ...blank(category),
  title,
  description,
  theme,
  sections,
})
const optional = (text) => q('long', text, { required: false })
function check(text) {
  const item = q('passfail', text, { points: 1 })
  item.correct = [item.options[0].id]
  item.options[1].flag = true
  return item
}
const quality = check('Does the work meet the agreed standard?')
const irrigation = q('yesna', 'Does this property have irrigation?')
const operational = q('yesno', 'Is the irrigation operational?', { when: match(irrigation) })
const issue = q('multi', 'What needs attention?', {
  options: ['Broken sprinkler head', 'Underground leak', 'Other'].map(choice),
  when: match(operational, 1),
})
const order = q('yesno', 'Has a work order been submitted?', { when: match(issue, 1) })
const units = q('quantity', 'How many HVAC units are on site?', { min: 0, max: 30 })
function quiz(text, answers, index, feedback) {
  const options = answers.map(choice)
  return q('choice', text, { options, points: 1, correct: [options[index].id], feedback })
}
export const templates = [
  doc(
    'Inspection',
    'PM Quality Assurance Inspection',
    'Check the maintenance record, evaluate the finished work and document any gaps.',
    'blue',
    s(
      'Visit record',
      q('storeNumber', 'Store number'),
      q('date', 'Inspection date'),
      q('text', 'Work order number'),
    ),
    s(
      'Quality checks',
      check('Is the service record complete?'),
      check('Is the work area clean?'),
      quality,
      q('photo', 'Photograph the issue', { when: match(quality, 1), max: 3 }),
      q('long', 'What should change?', { when: match(quality, 1) }),
    ),
  ),
  doc(
    'Inspection',
    'Landscaping Property Assessment',
    'Walk the grounds and follow irrigation issues through to a work order.',
    'green',
    s(
      'Grounds',
      q('storeNumber', 'Store number'),
      q('rating', 'Overall condition of landscaping'),
      q('yesno', 'Is there a retention pond?'),
    ),
    s(
      'Irrigation',
      irrigation,
      operational,
      issue,
      q('quantity', 'How many sprinkler heads are damaged?', { min: 1, when: match(issue) }),
      q('text', 'Where is the leak?', { when: match(issue, 1) }),
      order,
      q('text', 'Enter the work order number', { when: match(order) }),
      q('long', 'Explain why no order has been submitted', { when: match(order, 1) }),
      q('long', 'Describe the other issue', { when: match(issue, 2) }),
      q('photo', 'Photograph the affected area', { when: match(operational, 1), max: 4 }),
    ),
  ),
  doc(
    'Quiz or Test',
    'Technician Knowledge Test',
    'Practice recording accurate inspections. This assessment does not confer certification.',
    'violet',
    s(
      'Recording a visit',
      quiz(
        'You counted no exterior units. What should you record?',
        ['Leave it blank', '0', 'Not applicable'],
        1,
        'Zero records a completed count.',
      ),
      quiz(
        'Where should the serial number for a second unit go?',
        ['A new unit entry', 'The first unit entry', 'The store address'],
        0,
        'Create one entry for each unit.',
      ),
      quiz(
        'Which image documents a damaged panel most clearly?',
        ['An unrelated entrance', 'An image of the inspector', 'A clear view of the damage'],
        2,
        'Include the defect in the frame.',
      ),
      quiz(
        'A submitted work order is awaiting review. What can you confirm?',
        ['The repair is complete', 'The order was submitted'],
        1,
        'Submission does not indicate repair.',
      ),
      quiz(
        'When can you rely on a draft being saved?',
        ['After save confirmation', 'Immediately after typing'],
        0,
        'Wait for confirmation before leaving.',
      ),
    ),
  ),
  doc(
    'Survey',
    'Vendor Performance Evaluation',
    'Record observations about a specific service visit.',
    'slate',
    s(
      'Service visit',
      q('vendor', 'Service provider'),
      q('date', 'Visit date'),
      q('service', 'Service category'),
      q('yesna', 'Was the work completed on time?'),
      q('matrix', 'How would you rate the visit?', { rows: ['Communication', 'Workmanship', 'Cleanup'] }),
      optional('What would improve the next visit?'),
    ),
  ),
  doc(
    'Inspection',
    'Equipment Condition Inspection',
    'Record each HVAC unit separately, including its location, condition and photo.',
    'charcoal',
    s(
      'HVAC inventory',
      q('storeNumber', 'Store number'),
      units,
      q('repeat', 'HVAC unit', {
        countFrom: units.id,
        min: 0,
        max: 30,
        fields: [
          q('text', 'Manufacturer'),
          q('text', 'Model'),
          q('text', 'Serial number'),
          q('text', 'Location'),
          q('passfail', 'Condition'),
          q('photo', 'Photograph'),
        ],
      }),
    ),
  ),
  doc(
    'Employee Assessment',
    'Employee Ride-Along Assessment',
    'Capture examples from the visit and agree on the next coaching step.',
    'blue',
    s(
      'Observation',
      q('employee', 'Team member'),
      q('date', 'Ride-along date'),
      q('long', 'Describe the observed task'),
      q('long', 'What worked well?'),
      optional('What needs practice?'),
    ),
    s('Next step', q('long', 'What action did you agree on?'), q('date', 'Next check-in')),
  ),
  doc(
    'Survey',
    'General Team Feedback',
    'Five short questions about recent work and ways to support the team.',
    'violet',
    s(
      'Your experience',
      q('satisfaction', 'How was your week?'),
      q('rating', 'How clear are your priorities?'),
      q('yesno', 'Do you have the tools you need?'),
      optional('What is going well?'),
      optional('What would you change?'),
    ),
  ),
  doc(
    'Checklist',
    'Store Visit Checklist',
    'Confirm the main steps of a routine visit.',
    'green',
    s(
      'Walkthrough',
      q('storeNumber', 'Store number'),
      q('ack', 'Checked in on arrival'),
      q('ack', 'Reviewed open issues'),
      q('ack', 'Recorded visit findings'),
      optional('Follow-up notes'),
    ),
  ),
  doc(
    'Employee Assessment',
    'Blank Operational Assessment',
    'Start with a single observation and add your own sections.',
    'neutral',
    s('Observations', q('long', 'What did you observe?')),
  ),
]
