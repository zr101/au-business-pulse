// Shared by every page: data loading, DOM building (text only, never innerHTML for data),
// formatting, the theme toggle and the masthead dateline.
import '../style.css'

export const BASE = import.meta.env.BASE_URL
export const SITE = 'https://zr101.github.io/au-business-pulse/'
export const REPO = 'https://github.com/zr101/au-business-pulse'
export const SOURCE = 'ASIC and ABR data (CC BY 3.0 AU) via AU Business Pulse'

// ------------------------------------------------------------------ data
const cache = new Map()
export function load(rel) {
  if (!cache.has(rel)) {
    cache.set(rel, fetch(BASE + rel).then((r) => {
      if (!r.ok) throw new Error(`${rel} could not be loaded (HTTP ${r.status})`)
      return r.json()
    }))
  }
  return cache.get(rel)
}
export const api = (path) => load(`data/api/v1/${path}`)

// ------------------------------------------------------------------ DOM
export function h(tag, attrs, ...children) {
  const svg = ['svg', 'path', 'polyline', 'circle', 'line', 'rect', 'g', 'text'].includes(tag)
  const el = svg ? document.createElementNS('http://www.w3.org/2000/svg', tag) : document.createElement(tag)
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v)
    else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v)
    else el.setAttribute(k, v === true ? '' : v)
  }
  append(el, children)
  return el
}
function append(el, children) {
  for (const c of children.flat(Infinity)) {
    if (c == null || c === false) continue
    el.append(c instanceof Node ? c : document.createTextNode(String(c)))
  }
}
export const $ = (sel, root = document) => root.querySelector(sel)
export function fill(el, ...children) {
  el.replaceChildren()
  append(el, children)
  return el
}

// ------------------------------------------------------------------ formatting
const nf = new Intl.NumberFormat('en-AU')
const nf1 = new Intl.NumberFormat('en-AU', { minimumFractionDigits: 1, maximumFractionDigits: 1 })
const cf = new Intl.NumberFormat('en-AU', { notation: 'compact', maximumFractionDigits: 1 })
export const int = (n) => (n == null ? '—' : nf.format(Math.round(n)))
export const one = (n) => (n == null ? '—' : nf1.format(n))
export const compact = (n) => (n == null ? '—' : Math.abs(n) < 10000 ? nf.format(n) : cf.format(n))
export const short = (n) => (n == null ? '—' : cf.format(n))
export const MINUS = '\u2212'
export function signed(x, digits = 1) {
  if (x == null || !Number.isFinite(x)) return '—'
  const s = Math.abs(x * 100).toFixed(digits)
  return `${x > 0 && s !== (0).toFixed(digits) ? '+' : x < 0 && s !== (0).toFixed(digits) ? MINUS : ''}${s}%`
}
export const pct = (x, digits = 1) => (x == null ? '—' : `${(x * 100).toFixed(digits)}%`)
export const change = (now, before) => (before ? now / before - 1 : null)

export const utc = (iso) => new Date(iso.length === 7 ? `${iso}-01T00:00:00Z` : `${iso}T00:00:00Z`)
const dShort = new Intl.DateTimeFormat('en-AU', { day: 'numeric', month: 'short', timeZone: 'UTC' })
const dFull = new Intl.DateTimeFormat('en-AU', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' })
const dLong = new Intl.DateTimeFormat('en-AU', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' })
const mFull = new Intl.DateTimeFormat('en-AU', { month: 'short', year: 'numeric', timeZone: 'UTC' })
export const day = (iso) => dShort.format(utc(iso))
export const date = (iso) => dFull.format(utc(iso))
export const longDate = (iso) => dLong.format(utc(iso))
export const month = (iso) => mFull.format(utc(iso))
export function weekRange(start, end) {
  const a = utc(start), b = utc(end)
  if (a.getUTCFullYear() !== b.getUTCFullYear()) return `${date(start)} – ${date(end)}`
  if (a.getUTCMonth() !== b.getUTCMonth()) return `${day(start)} – ${date(end)}`
  return `${a.getUTCDate()}–${dLong.format(b)}`
}
export const addDays = (iso, n) => new Date(utc(iso).getTime() + n * 864e5).toISOString().slice(0, 10)

// ------------------------------------------------------------------ URL state
export const param = (k) => new URLSearchParams(location.search).get(k)
export function setParams(obj) {
  const u = new URL(location.href)
  for (const [k, v] of Object.entries(obj)) (v == null || v === '' ? u.searchParams.delete(k) : u.searchParams.set(k, v))
  history.replaceState(null, '', u)
}

// ------------------------------------------------------------------ theme
const listeners = new Set()
export const onTheme = (fn) => listeners.add(fn)
export const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim()
/** Resolve "var(--x)" (or a plain colour) to a concrete colour, for SVG that must stand alone. */
export const colour = (c) => (c.startsWith('var(') ? css(c.slice(4, -1)) : c)
function setTheme(t) {
  const root = document.documentElement
  if (t === 'auto') delete root.dataset.theme
  else root.dataset.theme = t
  try { t === 'auto' ? localStorage.removeItem('theme') : localStorage.setItem('theme', t) } catch { /* private mode */ }
  label()
  listeners.forEach((fn) => fn())
}
function label() {
  const b = $('[data-theme-toggle]')
  if (b) b.textContent = `Theme: ${document.documentElement.dataset.theme || 'auto'}`
}

// ------------------------------------------------------------------ masthead
const STALE_DAYS = 16
function ageDays(iso) {
  return (Date.now() - utc(iso).getTime()) / 864e5
}
function dateline(meta) {
  const el = $('[data-dateline]')
  if (!el || !meta) return
  const s = meta.sources, w = meta.reporting_week
  const item = (text, iso, stale) => h('span', null, `${text} `, h('b', null, iso ? day(iso) : '—'),
    stale ? h('span', { class: 'badge-stale' }, ' not updated for over two weeks') : null)
  fill(el,
    h('span', null, 'Week of ', h('b', null, weekRange(w.start, w.end))),
    item('Business names to', s.bn.data_through, ageDays(s.bn.data_through) > STALE_DAYS),
    item('Companies to', s.co.data_through, ageDays(s.co.data_through) > STALE_DAYS),
    item('ABN extract', s.abr.extract_date, s.abr.extract_date && ageDays(s.abr.extract_date) > STALE_DAYS),
    h('span', null, 'Updated ', h('b', null, date(meta.built_at.slice(0, 10)))))
}
function pulse(bn) {
  const svg = $('[data-pulse]')
  if (!svg || !bn) return
  const v = bn.registrations.slice(-52)
  const max = Math.max(...v), min = Math.min(...v)
  const pts = v.map((y, i) => `${(i / (v.length - 1)) * 120},${26 - ((y - min) / (max - min || 1)) * 24}`).join(' ')
  fill(svg, h('polyline', { points: pts, fill: 'none', stroke: 'currentColor', 'stroke-width': 2,
    'stroke-linejoin': 'round', 'stroke-linecap': 'round', 'vector-effect': 'non-scaling-stroke' }))
}

/** Call once per page. Resolves with meta.json. */
export async function initPage() {
  label()
  $('[data-theme-toggle]')?.addEventListener('click', () => {
    const order = ['auto', 'light', 'dark']
    setTheme(order[(order.indexOf(document.documentElement.dataset.theme || 'auto') + 1) % 3])
  })
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => listeners.forEach((fn) => fn()))
  const [meta, bn] = await Promise.all([api('meta.json'), api('series/bn_weekly.json').catch(() => null)])
  dateline(meta)
  pulse(bn)
  return meta
}

/** Scroll to the URL's #fragment once a page has built it: figures are created after their data loads,
 * too late for the browser's own scroll. */
export function scrollToHash() {
  let id = location.hash.slice(1)
  try { id = decodeURIComponent(id) } catch { return }
  if (id) document.getElementById(id)?.scrollIntoView()
}

/** Show a failure where content should be, without hiding the rest of the page. */
export function failed(el, err) {
  fill(el, h('p', { class: 'error' }, `Sorry, this part could not be loaded: ${err.message}.`))
  console.error(err)
}

export async function copyText(text, statusEl, done = 'Copied') {
  try {
    await navigator.clipboard.writeText(text)
    if (statusEl) statusEl.textContent = done
  } catch {
    if (statusEl) statusEl.textContent = 'Copy failed: select and copy the text instead'
  }
  if (statusEl) setTimeout(() => { statusEl.textContent = '' }, 2500)
}
