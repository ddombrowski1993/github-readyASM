import setup from './setupVideo.json'
import catalog from './trainingCatalog.json'

const recordings = import.meta.glob('./[0-9][0-9]Video.json', {eager:true, import:'default'})

export function trainingLibrary(allowed, page, filter) {
  return Object.entries(catalog).map(([category, entries]) => {
    const lessons = []
    for (const [number, parent, level, feature] of entries) {
      const lesson = number === '01' ? setup : recordings['./'+number+'Video.json']
      if (!lesson || !allowed(parent) || (feature && !allowed(feature))) continue
      if (page && page !== parent && !(parent === 'Published schedules' && page === 'View Schedule')) continue
      const keywords = [category,level,level+' operations',parent,feature || '',lesson.title,lesson.description,'video training','video '+number,
        ...lesson.chapters.map(row=>row.title)]
      if (keywords.some(text=>text.toLowerCase().includes(filter))) lessons.push({...lesson,number,category,level})
    }
    return {category,lessons}
  }).filter(group=>group.lessons.length)
}
