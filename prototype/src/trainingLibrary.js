import setup from './setupVideo.json'

const recordings = import.meta.glob('./[0-9][0-9]Video.json', {eager:true, import:'default'})
// Numbers are permanent identifiers, independent of display order.
const groups = [
  ['Getting Started', [['01','Getting Started']]],
  ['Standard Operations', [
    ['02','Stores'], ['03','Employees'], ['04','Areas & Maps'],
    ['06','PMT Monthly Scheduler'], ['07','BET Scheduler'], ['08','Calibration'],
    ['09','Published schedules'], ['10','Schedule reconciliation'], ['11','Carryover & Backlog'],
  ]],
  ['Advanced Operations', [
    ['12','Stores'], ['13','Employees'], ['14','Areas & Maps'],
    ['05','Areas & Maps','Territory scenarios'], ['15','PMT Monthly Scheduler'],
    ['16','PMT Monthly Scheduler','PMT draft route editing'], ['17','Published schedules'],
  ]],
]

export function trainingLibrary(allowed, page, filter) {
  return groups.map(([category, entries]) => {
    const lessons = []
    for (const [number, parent, feature] of entries) {
      const lesson = number === '01' ? setup : recordings['./'+number+'Video.json']
      if (!lesson || !allowed(parent) || (feature && !allowed(feature))) continue
      if (page && page !== parent && !(parent === 'Published schedules' && page === 'View Schedule')) continue
      const keywords = [category,parent,feature || '',lesson.title,lesson.description,'video training','video '+number,
        ...lesson.chapters.map(row=>row.title)]
      if (keywords.some(text=>text.toLowerCase().includes(filter))) lessons.push({...lesson,number,category})
    }
    return {category,lessons}
  }).filter(group=>group.lessons.length)
}
