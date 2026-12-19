// A chart's frame: title, subtitle, legend, the plot, its table twin, and the CSV / SVG / link
// actions. Every value a chart shows is also in its table, and the downloads carry the source.
import { colour, copyText, fill, h, onTheme, SITE, SOURCE } from './page.js'

function download(name, text, type) {
  const url = URL.createObjectURL(new Blob([text], { type }))
  const a = h('a', { href: url, download: name })
  document.body.append(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 2000)
}

function csv(columns, rows, source) {
  const esc = (v) => {
    const s = v == null ? '' : String(v)
    return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
  }
  const lines = [[...columns.map((c) => c.key), 'source'], ...rows.map((r) => [...columns.map((c) => r[c.key]), source])]
  return lines.map((l) => l.map(esc).join(',')).join('\n') + '\n'
}

function table(title, columns, rows) {
  return h('table', { class: 'data-table' },
    h('caption', null, title),
    h('thead', null, h('tr', null, columns.map((c) => h('th', { scope: 'col', class: c.num ? 'num' : null }, c.label)))),
    h('tbody', null, rows.map((r) => h('tr', null, columns.map((c, i) => {
      const v = c.format ? c.format(r[c.key], r) : r[c.key] ?? '—'
      return i === 0 ? h('th', { scope: 'row' }, v) : h('td', { class: c.num ? 'num' : null }, v)
    })))))
}

/** Wrap an exported chart SVG with its title and source line, using concrete colours. */
/** Break text at spaces into lines of at most n characters; a longer word gets a line to itself. */
function wrapText(text, n) {
  const lines = []
  for (const word of text.split(' ')) {
    const last = lines.length - 1
    if (last >= 0 && lines[last].length + 1 + word.length <= n) lines[last] += ` ${word}`
    else lines.push(word)
  }
  return lines
}

function standalone(svg, title, source) {
  const src = svg.cloneNode(true)
  const w = Math.ceil(+src.getAttribute('width') || svg.getBoundingClientRect().width)
  const ht = Math.ceil(+src.getAttribute('height') || svg.getBoundingClientRect().height)
  const pad = 20, top = 44
  // A long source would run off a narrow chart, so wrap it, allowing 6px a character at 11px.
  const lines = wrapText(`Source: ${source}. ${SITE}`, Math.floor(w / 6))
  const W = w + 2 * pad, H = ht + top + 26 + 14 * lines.length
  src.setAttribute('x', pad)
  src.setAttribute('y', top)
  src.setAttribute('width', w)
  src.setAttribute('height', ht)
  const out = h('svg', { xmlns: 'http://www.w3.org/2000/svg', width: W, height: H, viewBox: `0 0 ${W} ${H}`,
    'font-family': 'Schibsted Grotesk, Helvetica, Arial, sans-serif' },
  h('rect', { width: W, height: H, fill: colour('var(--page)') }),
  h('text', { x: pad, y: 28, 'font-size': 16, 'font-weight': 700, fill: colour('var(--ink)') }, title),
  src,
  ...lines.map((line, i) => h('text', { x: pad, y: ht + top + 24 + 14 * i, 'font-size': 11, fill: colour('var(--ink-2)') }, line)))
  return '<?xml version="1.0" encoding="UTF-8"?>\n' + new XMLSerializer().serializeToString(out)
}

export function legend(items) {
  return h('ul', { class: 'legend' }, items.map((it) => h('li', null,
    h('span', { class: it.kind === 'rect' ? 'key-rect' : it.kind === 'dot' ? 'key-dot' : 'key-line',
      style: it.kind === 'rect' || it.kind === 'dot' ? { background: it.color } : { color: it.color } }),
    it.label)))
}

/**
 * figure(parent, {id, title, sub, note, legend: [{label, color, kind}], source})
 * .draw(fn): fn(body, width) renders the chart and may return {svg: () => SVGElement}; re-run on
 *            resize and theme change.
 * .data({columns: [{key, label, num, format}], rows}): the table view and the CSV.
 */
export function figure(parent, o) {
  const id = o.id, source = o.source ?? SOURCE
  const status = h('p', { class: 'viz-status', 'aria-live': 'polite' })
  const body = h('div', { class: 'viz-body' })
  const tableEl = h('div', { class: 'table-wrap', id: `${id}-table`, hidden: true })
  const legendEl = h('div')
  const noteEl = h('p', { class: 'viz-note' })
  const subEl = h('p', { class: 'viz-sub' })
  let dataSpec = null, drawFn = null, rendered = null, lastWidth = 0

  const tableBtn = h('button', { type: 'button', 'aria-pressed': 'false', 'aria-controls': `${id}-table` }, 'Table')
  const csvBtn = h('button', { type: 'button' }, 'CSV')
  const svgBtn = h('button', { type: 'button' }, 'SVG')
  const linkBtn = h('button', { type: 'button' }, 'Link')
  const titleEl = h('h3', { class: 'viz-title', id: `${id}-title` }, o.title)
  const root = h('figure', { class: 'viz', id, 'aria-labelledby': `${id}-title` },
    h('div', { class: 'viz-head' },
      h('div', { class: 'viz-titles' }, titleEl, subEl),
      h('div', { class: 'viz-actions' }, tableBtn, csvBtn, svgBtn, linkBtn)),
    legendEl, body, tableEl, noteEl, status)
  parent.append(root)

  const api = {
    root, body, status,
    title(t) { titleEl.textContent = t; o.title = t; return api },
    sub(t) { fill(subEl, t ?? ''); subEl.hidden = !t; return api },
    note(...t) { fill(noteEl, ...t); noteEl.hidden = !t.length || t[0] == null; return api },
    legend(items) { fill(legendEl, items && items.length ? legend(items) : null); return api },
    data(spec) {
      dataSpec = spec
      if (!tableEl.hidden) fill(tableEl, table(o.title, spec.columns, spec.rows))
      return api
    },
    draw(fn) { drawFn = fn; redraw(true); return api },
    loading(on) { body.classList.toggle('loading', on); return api },
  }
  api.sub(o.sub)
  api.note(o.note)
  api.legend(o.legend)

  function redraw(force) {
    if (!drawFn || tableEl.hidden === false) return
    const w = Math.floor(body.clientWidth || root.clientWidth)
    if (!force && Math.abs(w - lastWidth) < 1) return
    lastWidth = w
    rendered = drawFn(body, w) || null
  }
  new ResizeObserver(() => redraw(false)).observe(root)
  onTheme(() => redraw(true))

  tableBtn.addEventListener('click', () => {
    const on = tableEl.hidden
    tableBtn.setAttribute('aria-pressed', String(on))
    tableEl.hidden = !on
    body.hidden = on
    legendEl.hidden = on
    if (on && dataSpec) fill(tableEl, table(o.title, dataSpec.columns, dataSpec.rows))
    if (!on) redraw(true)
  })
  csvBtn.addEventListener('click', () => {
    if (!dataSpec) return
    download(`${id}.csv`, csv(dataSpec.columns, dataSpec.rows, source), 'text/csv;charset=utf-8')
    status.textContent = 'CSV downloaded'
  })
  svgBtn.addEventListener('click', () => {
    // With the table open, redraw() is a no-op, so draw the current chart into the hidden body first.
    if (body.hidden && drawFn) rendered = drawFn(body, Math.floor(root.clientWidth)) || null
    const svg = rendered?.svg?.()
    if (!svg) { status.textContent = 'No chart to export'; return }
    download(`${id}.svg`, standalone(svg, o.title, source), 'image/svg+xml')
    status.textContent = 'SVG downloaded'
  })
  linkBtn.addEventListener('click', () => {
    copyText(`${location.origin}${location.pathname}${location.search}#${id}`, status, 'Link copied')
  })
  return api
}
