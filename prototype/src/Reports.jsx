import ReportPresets from './ReportPresets'
import {usePageState} from './everyday'
import {SectionHint} from './ContextHelp'
import {SectionActions, SectionCenter, catalogSections} from './SectionExports'
import React, { lazy, Suspense, useState } from 'react'
import { ClipboardList, Download } from 'lucide-react'
import { Button, focusTask, Panel, Select, Stat } from './ui'
import { Pending, post, useResource } from './live'
import { Grid } from './RecordTable'

const WeeklyPmUpload = lazy(() => import('./WeeklyPmUpload'))
const ReportChart = lazy(() => import('./ReportChart'))

const reportGroups = {
  'Where do we need attention?':['Executive Summary','Exception / Problem Report','Data Quality','Weather Impact'],
  'Who is covering the work?':['Individual Performance','Team Performance','Workload / Store Assignment','Geographic Coverage Report','Manager Roll-Up'],
  'What was completed?':['Schedule Completion','PM Completion','Follow-Up Report','Deferred Work Order Report'],
}
const initial = {
  type: 'Executive Summary', range: 'This Week', work_group: 'All Work Groups', scope: 'workspace',
  employee: 'All', team: 'All', city: 'All', status: 'All', priority: 'All', exceptions_only: false,
}
const readable = value => value.replaceAll('_', ' ').replace(/^./, letter => letter.toUpperCase())

export default function Reports(props) {
  const { workspace, onExpired, preset, manager, rememberView, availability } = props
  const path = 'workspaces/' + workspace + '/reports'
  const [template, setTemplate] = useState('Custom')
  const [form, setForm] = usePageState('report'+(manager||''),{ ...initial, ...preset })
  React.useEffect(() => rememberView?.(form.scope === 'managed' ? 'managed' : ''), [form.scope, rememberView])
  // Refresh options and retire old previews without discarding the workbook or filters.
  return <>
    {!manager && <details className="panel"><summary>Upload weekly PM report<SectionHint title="Upload weekly PM report"/></summary>
      <Suspense fallback={<Pending />}><WeeklyPmUpload path={path + '/weekly-pm'} onExpired={onExpired} /></Suspense>
    </details>}
    <ReportBuilder key={availability} {...props} path={path} template={template} setTemplate={setTemplate}
      form={form} setForm={setForm} />
  </>
}

function ReportBuilder({ workspace, path, role, navigate, onExpired, manager, template, setTemplate, form, setForm }) {
  const scope = manager ? { reporting_manager: manager } : {}
  const action = operation => path + '/' + operation + (manager ? '?' + new URLSearchParams(scope) : '')
  const [removed, setRemoved] = useState(false)
  const { data, error, pending } = useResource(path + '?' + new URLSearchParams({ ...scope, scope: form.scope }), onExpired, true)
  const [report, setReport] = useState(null)
  const preview = React.useRef(null)
  const configuration = React.useRef(null)
  function editReport() {
    configuration.current.open = true
    configuration.current.querySelector('summary').focus({preventScroll:true})
    configuration.current.scrollIntoView({block:'start'})
  }
  React.useEffect(() => {
    if (report) focusTask(preview.current)
  }, [report])
  const [recipe, setRecipe] = useState(null)
  const [selectedTable, selectTable] = useState('')
  const [detail, setDetail] = useState(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState('')
  const [notice, setNotice] = useState('')

  React.useEffect(() => {
    if (!data || pending || error) return
    const typeRemoved = !data.types.includes(form.type)
    const groupRemoved = !data.groups.includes(form.work_group)
    if ((!typeRemoved || !form.type) && (!groupRemoved || !form.work_group)) return
    setRemoved(true)
    setTemplate('Custom')
    setForm(previous => ({ ...previous, ...(typeRemoved ? {type: ''} : {}), ...(groupRemoved ? {work_group: ''} : {}) }))
  }, [data, pending, error, form.type, form.work_group, setForm, setTemplate])
  const missing=data?Object.entries({...data.choices,status:data.statuses,priority:data.priorities,range:data.ranges})
    .filter(([field,items])=>form[field] && form[field]!=='All' && !items.some(v=>(v.value??v)===form[field]))
    .map(([key])=>readable(key)):[]
  const valid = data?.types.includes(form.type) && data.groups.includes(form.work_group) && !missing.length
  function apply(settings) {
    const values={...initial,scope:form.scope}
    for(const key of [...Object.keys(initial),'report_week','start','end']){
      if(key!=='scope' && ['boolean','string'].includes(typeof settings[key])) values[key]=settings[key]
    }
    setForm(values);setTemplate('Custom');setReport(null);setNotice('');setProblem('');setDetail(null)
  }

  function change(key, value) {
    setForm(previous => ({ ...previous, [key]: value, ...(key === 'type'
      ? { exceptions_only: ['Exception / Problem Report', 'Data Quality'].includes(value), report_week: '' } : {}) }))
    setReport(null)
    setProblem('')
  }

  function selectTemplate(value) {
    setTemplate(value)
    const preset = data.templates[value]
    if (!preset) return
    const [type, range] = preset
    setForm({ ...initial, scope: form.scope, type, range, exceptions_only: ['Exception / Problem Report', 'Data Quality'].includes(type) })
    setReport(null)
  }

  async function generate(event) {
    event.preventDefault()
    if (busy || pending || error || !valid) return
    setNotice('')
    setReport(null)
    setBusy(true)
    setProblem('')
    try {
      const result = await post(action('preview'), form)
      setReport(result)
      setDetail(null)
      setRecipe({ ...form, revision: result.revision })
      selectTable(result.tables.find(table => table.total)?.name ?? result.tables[0]?.name ?? '')
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setProblem(failure.message)
    } finally { setBusy(false) }
  }

  async function detailPage(page) {
    if (page === 1) { setDetail(null); return }
    setBusy(true)
    setProblem('')
    try {
      setDetail(await post(action('detail'), { ...recipe, table: selectedTable, page }))
    } catch (failure) {
      if (failure.status === 401) onExpired()
      else setProblem(failure.message)
    } finally { setBusy(false) }
  }

  async function download(format) {
    setNotice('')
    setBusy(true)
    setProblem('')
    try {
      const response = await fetch('/api/' + action(format), {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(recipe),
      })
      if (response.status === 401) { onExpired(); return }
      if (!response.ok) {
        const body = await response.json().catch(() => ({}))
        throw new Error(body.error || 'Could not export the report.')
      }
      const url = URL.createObjectURL(await response.blob())
      const link = document.createElement('a')
      link.href = url
      link.download = response.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1] ?? ('field-planner-report.' + format)
      link.click()
      setNotice('Download started for ' + link.download)
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (failure) {
      setProblem(failure.message)
    } finally { setBusy(false) }
  }

  if (!data) return <Pending error={error} />
  function switchScope(scope) {
    setForm(previous => ({ ...previous, scope, employee: 'All', team: 'All', city: 'All',
      ...(scope === 'workspace' && previous.type === 'Manager Roll-Up' ? { type: 'Executive Summary' } : {}),
    }))
    if (scope === 'workspace' && form.type === 'Manager Roll-Up') setTemplate('Custom')
    setReport(null)
    setProblem('')
  }
  const guide = data.guides[form.type]
  const optional = [...Object.keys(data.choices),'status','priority']
  const applied = optional.filter(key=>form[key] && form[key]!=='All')
  const criteria = recipe && [recipe.work_group,recipe.exceptions_only && 'Exceptions only',
    recipe.type==='PM Completion' && (recipe.report_week ? 'Upload week · '+recipe.report_week : 'All upload weeks'),
    ...optional.filter(key=>recipe[key] && recipe[key]!=='All').map(key=>readable(key)+' · '+recipe[key])].filter(Boolean)
  function clearOptional() {
    setForm(previous=>({...previous,...Object.fromEntries(optional.map(key=>[key,'All']))}))
    setReport(null)
    setProblem('')
  }
  const sectionProps = {workspace, filters:{...recipe,...scope}}
  const table = detail?.name === selectedTable ? detail : report?.tables.find(item => item.name === selectedTable)
  const chartTables = report?.tables.filter(item => item.total && item.columns.includes('Count'))
  return <>
    <Panel title="Generate an operations report" className="report-builder"
      subtitle="Preview before downloading Excel, PDF or CSV.">
      {error && <Pending error={error} />}
      {!!data.unavailable?.length && <p role="status">Reporting data unavailable for {data.unavailable.join(', ')}.</p>}
      {removed && !valid && <p role="alert">A report option is no longer available. Choose a report type and work group before generating.</p>}
      <ReportPresets key={form.scope+':'+manager} storage={['reports',workspace,form.scope,manager||''].join('/')}
        {...{apply,form,valid}} busy={busy||pending||!!error}/>
      {!!missing.length && !pending && <p role="alert">Review unavailable filters · {missing.join(', ')}.
        <Button onClick={()=>{clearOptional();if(missing.includes('Range'))change('range','This Week')}}>Clear unavailable filters</Button></p>}
      <details ref={configuration} open><summary>Report configuration</summary>
      <form onSubmit={generate} aria-busy={busy || pending}>
        {pending && !error && <p role="status">Loading reporting filters…</p>}
        <div className="filterbar form-fields report-choices">
          {['Manager', 'Admin'].includes(role) && <Select label="Report scope" value={form.scope} disabled={busy}
            options={[{ value: 'workspace', label: 'Current workspace' }, { value: 'managed', label: 'All managed areas' }]}
            onChange={switchScope} />}
          <fieldset disabled={busy || pending || !!error} style={{display:"contents"}}>
          <Select label="Report template" value={template} options={['Custom', ...Object.keys(data.templates)]} onChange={selectTemplate} />
          <label className="select-control"><span>Report type</span><select aria-label="Report type" value={form.type} onChange={event=>{
            setTemplate('Custom'); change('type',event.target.value)
          }}>
            {!form.type && <option value="">Choose a report</option>}
            {Object.entries(reportGroups).map(([question,types])=>{
              const choices=types.filter(type=>data.types.includes(type))
              return choices.length ? <optgroup key={question} label={question}>
                {choices.map(type=><option key={type} value={type}>{type}</option>)}</optgroup> : null
            })}
            {data.types.filter(type=>!Object.values(reportGroups).flat().includes(type)).map(type=><option key={type} value={type}>{type}</option>)}
          </select></label>
          <Select label="Date range" value={form.range} options={data.ranges} onChange={value => change('range', value)} />
          {form.type === 'PM Completion' && <label className="select-control">PM upload week
            <input type="date" aria-label="PM upload week" value={form.report_week || ''} onChange={e => change('report_week', e.target.value)} />
          </label>}
          {form.range === 'Custom Date Range' && ['start', 'end'].map(key => <label className="select-control" key={key}>
            {readable(key)} <input aria-label={readable(key)} type="date" required value={form[key] ?? ''}
              onChange={event => change(key, event.target.value)} />
          </label>)}
          </fieldset>
        </div>
        <fieldset disabled={busy || pending || !!error} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
        {guide && <div className="thresholds" aria-label="Report guide" role="group">
          <strong>{guide.answers}</strong>
          <p>{guide.use}</p>
          <span>{guide.includes}</span>
          {data.templates[template] && <p>Suggested date range for {template} · {data.templates[template][1]}</p>}
        </div>}
        {form.type === 'PM Completion' && <p className="thresholds">PM work orders use the selected upload week independently of the schedule date range. Leave it blank to include every upload.</p>}
        <div className="filterbar form-fields report-group">
          <Select label="Work group" value={form.work_group} options={form.work_group ? data.groups : ['', ...data.groups]} onChange={value => change('work_group', value)} />
          <label className="checkbox-row"><input type="checkbox" checked={form.exceptions_only}
            onChange={event => change('exceptions_only', event.target.checked)} /> Exceptions only</label>
        </div>
        <details className="extra-tools report-filters">
          <summary>More filters · {applied.length ? applied.map(key=>readable(key)+' · '+form[key]).join(' / ') : 'Employee, team, city, status and priority'}</summary>
          <div className="filterbar form-fields">
          {Object.entries(data.choices).map(([key, choices]) => <Select key={key} label={readable(key)} value={form[key]}
            options={choices} onChange={value => change(key, value)} />)}
          <Select label="Status" value={form.status} options={data.statuses} onChange={value => change('status', value)} />
          <Select label="Priority" value={form.priority} options={data.priorities} onChange={value => change('priority', value)} />
          <Button type="button" disabled={!applied.length} onClick={clearOptional}>Clear additional filters</Button>
          </div>
        </details>
        <Button variant="primary" type="submit" disabled={busy || !valid}>{busy ? 'Working…' : 'Generate report'}</Button>
        {report && <Button type="button" onClick={()=>focusTask(preview.current)}>Return to preview</Button>}
        </fieldset>
      </form>
      </details>
      {!manager && <div className="help-actions">
        <Button destination="Work Order Analytics" navigate={navigate}>Open Work Order Analytics</Button>
        <Button destination="equipment" navigate={navigate}>Open Equipment Reporting</Button>
      </div>}
    </Panel>
    {problem && <p role="alert">{problem}</p>}
    {report && <>
      <div tabIndex={-1} ref={preview} role="region" aria-label="Report preview">
      <div className="result-summary">
        <div><strong>Report ready</strong>
          <div className="report-criteria" aria-label="Report selections">{criteria.map(item=><span key={item}>{item}</span>)}</div>
        </div>
        <Button disabled={busy} onClick={editReport}>Edit report settings</Button>
      </div>
      {notice && <p role="status">{notice}</p>}
      <Panel title={report.title} subtitle={[report.scope, report.date_range, report.generated_at].filter(Boolean).join(' · ')}
        action={<div className="download-row">{['xlsx', 'pdf', 'csv'].map(format => <Button icon={Download} key={format}
          disabled={busy || (format === 'csv' && !report.tables.some(table => table.total))} onClick={() => download(format)}>
          {({ xlsx: 'Download Excel', pdf: 'Download PDF', csv: 'Download detail CSV' })[format]}</Button>)}</div>}>
        <p>{report.purpose}</p>
        <div className="stats-grid">{Object.entries(report.summary).slice(0, 4).map(([label, value], index) => (
          <Stat key={label} label={label} value={value} icon={ClipboardList} tone={['green', 'blue', 'orange', 'teal'][index]} />
        ))}</div>
        <details><summary>All summary metrics</summary><SectionActions {...sectionProps} title="Summary metrics" id="builder.summary"/><Grid columns={{ item: 'Metric', value: 'Value' }}
          rows={Object.entries(report.summary).map(([item, value]) => ({ item, value }))} /></details>
      </Panel>
      </div>
      <div className="report-findings">
        <Panel title="Key findings" action={<SectionActions {...sectionProps} title="Key findings" id="builder.findings"/>}><ul>{report.insights.map(item => <li key={item}>{item}</li>)}</ul></Panel>
        <Panel title="Recommended actions" action={<SectionActions {...sectionProps} title="Recommended actions" id="builder.actions"/>}><ul>{report.actions.map(item => <li key={item}>{item}</li>)}</ul></Panel>
      </div>
      {!!chartTables.length && <Suspense fallback={<Pending />}>
        <ReportChart tables={chartTables} load={(table, page) => post(action('detail'), { ...recipe, table, page })}
          onExpired={onExpired} />
      </Suspense>}
      {table && <Panel title="Report details" action={<SectionActions {...sectionProps} id={"builder.table."+table.name} title={table.name}/>}>
        <div className="filterbar">
          <Select label="Detail table" disabled={busy} value={selectedTable} options={report.tables.map(item => ({
            value: item.name, label: item.name + ' · ' + item.total,
          }))} onChange={value => { setDetail(null); selectTable(value) }} />
          <span>{table.total.toLocaleString()} rows</span>
        </div>
        <Grid rows={table.rows} columns={Object.fromEntries(table.columns.map(column => [column, readable(column)]))} />
        {table.total > 25 && <div className="pagination"><span>Page {table.page}</span><div>
          <Button disabled={busy || table.page <= 1} onClick={() => detailPage(table.page - 1)}>Previous details</Button>
          <Button disabled={busy || table.page * 25 >= table.total} onClick={() => detailPage(table.page + 1)}>More details</Button>
        </div></div>}
      </Panel>}
      <SectionCenter {...sectionProps} context={'builder-'+recipe.type}
        sections={{...catalogSections('builder'),...Object.fromEntries(report.tables.map(t=>['builder.table.'+t.name,t.name]))}}/>
    </>}
  </>
}
