import setup from './setupVideo.json'

const recordings = import.meta.glob('./[0-9][0-9]Video.json', {eager:true, import:'default'})
const groups = [
  ['Getting Started & Initial Setup', ['Getting Started','Stores','Employees']],
  ['Geographic Planning', ['Areas & Maps','Territory scenarios']],
  ['Scheduling', ['PMT Monthly Scheduler','BET Scheduler','Calibration','Published schedules']],
  ['Reconciliation & Ongoing Operations', ['Schedule reconciliation','Carryover & Backlog']],
]

export function trainingLibrary(allowed, page, filter) {
  let index = 0
  return groups.map(([category, modules]) => {
    const lessons = []
    for (const id of modules) {
      const number = String(++index).padStart(2,'0')
      const lesson = number === '01' ? setup : recordings['./'+number+'Video.json']
      const parent = id === 'Territory scenarios' ? 'Areas & Maps' : id
      if (!lesson || !allowed(id) || !allowed(parent)) continue
      if (page && page !== parent && !(number === '09' && page === 'View Schedule')) continue
      const keywords = [category,id,lesson.title,lesson.description,'video training','video '+number,
        ...lesson.chapters.map(row=>row.title)]
      if (keywords.some(text=>text.toLowerCase().includes(filter))) lessons.push({...lesson,number})
    }
    return {category,lessons}
  }).filter(group=>group.lessons.length)
}
