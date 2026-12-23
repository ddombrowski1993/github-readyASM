import React from 'react'
import { ArrowDown, ArrowUp, ArrowUpDown, ChevronLeft, ChevronRight } from 'lucide-react'
import { Button } from './ui'

export function Grid({ columns, rows, id, action, order, onOrder }) {
  return <div className="table-wrap"><table><thead><tr>{Object.entries(columns).map(([key, name]) => {
    const asc = order === key, desc = order === '-' + key
    const Icon = asc ? ArrowUp : desc ? ArrowDown : ArrowUpDown
    return <th scope="col" key={key} aria-sort={asc ? 'ascending' : desc ? 'descending' : undefined}>
      {onOrder ? <button type="button" aria-label={'Sort by ' + name}
        title={asc ? 'Sort descending' : desc ? 'Restore original order' : 'Sort ascending'}
        onClick={() => onOrder(asc ? '-' + key : desc ? '' : key)}>
        {name}<Icon size={14} aria-hidden="true" /></button> : name}
    </th>
  })}{action && <th scope="col">Actions</th>}</tr></thead>
    <tbody>{rows.map((row, index) => <tr key={row[id] ?? index}>{Object.keys(columns).map(key => <td key={key}>{row[key] ?? '—'}</td>)}{action && <td>{action(row)}</td>}</tr>)}</tbody></table>
    {!rows.length && <p className="empty">No records match this view.</p>}</div>
}

export function Pager({ page, total, setPage, size = 25, allowJump = false }) {
  const lastPage = Math.max(1, Math.ceil(total / size))
  return <div className="pagination"><span>{total.toLocaleString()} results</span><div>
    <Button type="button" icon={ChevronLeft} disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
    {allowJump && lastPage > 1 ? <form key={page} className="page-jump" onSubmit={event => {
      event.preventDefault()
      setPage(Number(new FormData(event.currentTarget).get('page')))
    }}>
      <label className="select-control">Page
        <input name="page" type="number" min={1} max={lastPage} defaultValue={page} required />
      </label>
      <span>of {lastPage}</span>
      <Button type="submit">Go to page</Button>
    </form> : <span>Page {page}</span>}
    <Button type="button" icon={ChevronRight} disabled={page * size >= total} onClick={() => setPage(page + 1)}>Next</Button>
  </div></div>
}
