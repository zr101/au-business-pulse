// Chart forms used on the site. Lines are drawn with Observable Plot plus our own crosshair and
// keyboard layer; ranked, diverging and dumbbell bars are HTML rows (name, bar, figure) with a
// generated SVG for export. Colours always come from the validated palette (CSS variables).
import * as Plot from '@observablehq/plot'
import { colour, fill, h, int, short } from './page.js'

const FONT = "'Schibsted Grotesk Variable', system-ui, sans-serif"
let ctx2d
function textWidth(s, weight = 400, size = 12) {
  ctx2d ??= document.createElement('canvas').getContext('2d')
  ctx2d.font = `${weight} ${size}px ${FONT}`
  return ctx2d.measureText(String(s)).width
}

/** Ticks from zero in 1-2-5 steps, ending at or above max, so every axis label can share one format. */
function niceTicks(max, count) {
  const m = max > 0 ? max : 1
  const raw = m / count, p = 10 ** Math.floor(Math.log10(raw)), e = raw / p
  const step = p * (e >= Math.sqrt(50) ? 10 : e >= Math.sqrt(10) ? 5 : e >= Math.sqrt(2) ? 2 : 1)
  const ticks = Array.from({ length: Math.ceil(m / step - 1e-9) + 1 }, (_, i) => +(i * step).toPrecision(12))
  const digits = step < 1 ? Math.ceil(-Math.log10(step) - 1e-9) : 0
  const fixed = new Intl.NumberFormat('en-AU', { minimumFractionDigits: digits, maximumFractionDigits: digits })
  return { ticks, format: digits ? (v) => fixed.format(v) : ticks[ticks.length - 1] > 10000 ? short : int }
}

function tipRows(tip, title, rows) {
  fill(tip,
    title ? h('div', { class: 'tip-title' }, title) : null,
    rows.map((r) => h('div', { class: 'tip-row' },
      r.color ? h('span', { class: 'tip-key', style: { color: r.color } }) : h('span'),
      h('span', { class: 'tip-value' }, r.value),
      h('span', { class: 'tip-label' }, r.label))))
}

// ------------------------------------------------------------------ line chart
/**
 * lineChart(body, width, {
 *   title, x: Date[], series: [{label, values, color, width}], height, yFormat, valueFormat, xFormat,
 *   xTickFormat, xTicks, band: {from, to, label}, extra: (i) => [{value, label}], announce: (text) => void,
 *   endValue: bool (single series: print the last value at the end), strokeWidth
 * })
 */
export function lineChart(body, width, o) {
  const { x, series } = o
  const height = o.height ?? 260
  const ink = colour('var(--ink)'), ink2 = colour('var(--ink-2)'), rule = colour('var(--rule)')
  const base = colour('var(--baseline)'), tint = colour('var(--tint)')
  const cols = series.map((s) => colour(s.color))
  const valueFormat = o.valueFormat ?? int
  const lastIdx = series.map((s) => s.values.findLastIndex((v) => v != null))
  const all = series.flatMap((s) => s.values.filter((v) => v != null))
  const yt = niceTicks(all.length ? Math.max(...all) : 1, o.yTicks ?? 4)
  const yTop = yt.ticks[yt.ticks.length - 1]
  const yFormat = o.yFormat ?? yt.format
  const multi = series.length > 1
  const ends = series.map((s, si) => lastIdx[si] < 0 ? null
    : { x: x[lastIdx[si]], y: s.values[lastIdx[si]], si, text: multi ? s.label : (o.endValue ? valueFormat(s.values[lastIdx[si]]) : null) })
    .filter((e) => e && e.text)
  const top = 14, bottom = 28
  const ml = Math.ceil(Math.max(...yt.ticks.map((v) => textWidth(yFormat(v))))) + 14

  function render(withLabels) {
    const mr = withLabels && ends.length ? Math.ceil(Math.max(...ends.map((e) => textWidth(e.text, 650)))) + 16 : 14
    const data = series.map((s) => s.values.map((v, i) => ({ x: x[i], y: v })))
    const plot = Plot.plot({
      width, height, marginLeft: ml, marginRight: mr, marginTop: top, marginBottom: bottom,
      style: { fontFamily: FONT, fontSize: '12px', color: ink2, background: 'transparent', overflow: 'visible' },
      x: { type: 'utc', domain: [x[0], x[x.length - 1]] },
      y: { domain: [0, yTop] },
      marks: [
        o.band ? Plot.rect([o.band], { x1: 'from', x2: 'to', fill: tint }) : null,
        o.band ? Plot.text([o.band], { x: 'from', frameAnchor: 'top', dx: 5, dy: 2, textAnchor: 'start',
          text: () => o.band.label, fill: ink2, fontSize: 11 }) : null,
        Plot.gridY({ ticks: yt.ticks, stroke: rule, strokeOpacity: 1 }),
        Plot.axisY({ ticks: yt.ticks, tickFormat: yFormat, tickSize: 0, tickPadding: 8, label: null }),
        Plot.axisX({ ticks: o.xTicks ?? Math.max(2, Math.floor((width - ml - mr) / 95)), tickFormat: o.xTickFormat,
          tickSize: 0, tickPadding: 9, label: null }),
        Plot.ruleY([0], { stroke: base }),
        ...data.map((d, si) => Plot.line(d, { x: 'x', y: 'y', stroke: cols[si], strokeWidth: series[si].width ?? o.strokeWidth ?? 2,
          strokeLinejoin: 'round', strokeLinecap: 'round' })).reverse(),
        ...ends.map((e) => Plot.dot([e], { x: 'x', y: 'y', r: 4, fill: cols[e.si], stroke: colour('var(--page)'), strokeWidth: 2 })),
        ...(withLabels ? ends.map((e) => Plot.text([e], { x: 'x', y: 'y', text: 'text', dx: 9, textAnchor: 'start',
          fill: ink, fontWeight: 650, fontSize: 12 })) : []),
      ].filter(Boolean),
    })
    return { plot, mr }
  }

  let { plot, mr } = render(true)
  if (ends.length > 1) {                       // end labels that would collide fall back to the legend
    const ys = plot.scale('y')
    const py = ends.map((e) => ys.apply(e.y)).sort((a, b) => a - b)
    if (py.some((v, i) => i && v - py[i - 1] < 14)) ({ plot, mr } = render(false))
  }
  const xs = plot.scale('x'), ys = plot.scale('y')
  const wrap = h('div', { style: { position: 'relative' } }, plot)
  const line = h('div', { class: 'xhair', hidden: true })
  const dots = series.map(() => h('div', { class: 'xdot', hidden: true }))
  const tip = h('div', { class: 'tip', hidden: true, role: 'presentation' })
  const hit = h('div', {
    class: 'hit', tabindex: 0, role: 'group', 'aria-roledescription': 'chart',
    'aria-label': `${o.title}. Use the left and right arrow keys to read the values.`,
    style: { inset: 'auto', left: `${ml}px`, top: '0px', width: `${Math.max(0, width - ml - mr)}px`, height: `${height}px` },
  })
  wrap.append(line, ...dots, tip, hit)
  fill(body, wrap)

  const times = x.map((d) => +d)
  const nearest = (t) => {
    let lo = 0, hi = times.length - 1
    while (hi - lo > 1) { const mid = (lo + hi) >> 1; if (times[mid] < t) lo = mid; else hi = mid }
    return t - times[lo] <= times[hi] - t ? lo : hi
  }
  let cur = null
  function show(i, speak) {
    cur = i
    const px = xs.apply(x[i])
    Object.assign(line.style, { left: `${px}px`, top: `${top}px`, height: `${height - top - bottom}px` })
    line.hidden = false
    series.forEach((s, si) => {
      const v = s.values[i]
      dots[si].hidden = v == null
      if (v != null) Object.assign(dots[si].style, { left: `${px}px`, top: `${ys.apply(v)}px`, background: cols[si] })
    })
    const rows = series.map((s, si) => ({ value: valueFormat(s.values[i]), label: s.label, color: cols[si] }))
      .concat(o.extra ? o.extra(i) : [])
    const title = o.xFormat ? o.xFormat(x[i], i) : x[i].toISOString().slice(0, 10)
    tipRows(tip, title, rows)
    tip.hidden = false
    const tw = tip.offsetWidth
    tip.style.left = `${px + 14 + tw > width ? Math.max(0, px - 14 - tw) : px + 14}px`
    tip.style.top = `${top}px`
    if (speak && o.announce) o.announce(`${title}: ${rows.map((r) => `${r.label} ${r.value}`).join(', ')}`)
  }
  function hide() {
    cur = null
    line.hidden = tip.hidden = true
    dots.forEach((d) => { d.hidden = true })
  }
  hit.addEventListener('pointermove', (e) => {
    const px = e.clientX - wrap.getBoundingClientRect().left
    show(nearest(+xs.invert(px)))
  })
  hit.addEventListener('pointerleave', () => { if (document.activeElement !== hit) hide() })
  hit.addEventListener('focus', () => show(cur ?? Math.max(...lastIdx), true))
  hit.addEventListener('blur', hide)
  hit.addEventListener('keydown', (e) => {
    const n = times.length - 1
    const step = { ArrowLeft: -1, ArrowRight: 1, PageUp: -12, PageDown: 12 }[e.key]
    let i = cur ?? n
    if (step) i = Math.min(n, Math.max(0, i + step))
    else if (e.key === 'Home') i = 0
    else if (e.key === 'End') i = n
    else if (e.key === 'Escape') { hide(); return }
    else return
    e.preventDefault()
    show(i, true)
  })
  return { svg: () => plot }
}

/** A tile sparkline: the de-emphasis hue, latest point in the accent. Decorative; values are printed. */
export function sparkline(values) {
  const v = values.filter((x) => x != null)
  const W = 200, H = 30
  if (v.length < 2) return null
  const max = Math.max(...v), min = Math.min(...v)
  const px = (i) => (i / (v.length - 1)) * W
  const py = (y) => H - 3 - ((y - min) / (max - min || 1)) * (H - 6)
  return h('svg', { class: 'tile-spark', viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: 'none', 'aria-hidden': 'true', focusable: 'false' },
    h('polyline', { points: v.map((y, i) => `${px(i)},${py(y)}`).join(' '), fill: 'none', stroke: 'var(--mute)',
      'stroke-width': 2, 'vector-effect': 'non-scaling-stroke', 'stroke-linejoin': 'round' }),
    h('circle', { cx: px(v.length - 1), cy: py(v[v.length - 1]), r: 3.5, fill: 'var(--series-1)', stroke: 'var(--page)', 'stroke-width': 2 }))
}

// ------------------------------------------------------------------ bar lists
// rows: [{label, href, small, tip: [{value, label}], ...form fields}]
function list(body, rows, cells, o) {
  const tip = h('div', { class: 'tip', hidden: true })
  const ul = h('ul', { class: 'bars', 'aria-label': o.title })
  for (const r of rows) {
    const li = h('li', r.tip ? { tabindex: 0 } : null,
      h('span', { class: 'bar-label' }, r.href ? h('a', { href: r.href }, r.label) : r.label, r.small ? h('small', null, r.small) : null),
      ...cells(r))
    if (r.tip) {
      const on = () => {
        tipRows(tip, r.label, r.tip)
        tip.hidden = false
        const box = li.getBoundingClientRect(), outer = body.getBoundingClientRect()
        const left = Math.min(box.right - outer.left - tip.offsetWidth, box.left - outer.left + box.width * 0.45)
        tip.style.left = `${Math.max(0, left)}px`
        tip.style.top = `${box.bottom - outer.top + 4}px`
      }
      const off = () => { tip.hidden = true }
      li.addEventListener('pointerenter', on)
      li.addEventListener('pointerleave', () => { if (document.activeElement !== li) off() })
      li.addEventListener('focus', on)
      li.addEventListener('blur', off)
    }
    ul.append(li)
  }
  fill(body, ul, tip)
}

/** Ranked bars, one hue: compare magnitudes. rows: {value, display} */
export function rankBars(body, width, o) {
  const max = o.max ?? (Math.max(...o.rows.map((r) => r.value ?? 0)) || 1)
  const color = o.color ?? 'var(--series-1)'
  list(body, o.rows, (r) => [
    h('span', { class: 'bar-track' }, r.value ? h('span', { class: 'bar', style: { width: `${(r.value / max) * 100}%`, background: color } }) : null),
    h('span', { class: 'bar-value' }, r.display ?? int(r.value)),
  ], o)
  return { svg: () => listSvg(o.rows, width, (r, x0, w) => r.value
    ? [h('rect', { x: x0, y: 5, width: Math.max(1, (r.value / max) * w), height: 14, rx: 2, fill: colour(color) })] : [], o) }
}

/** Diverging bars around zero: change on a baseline. rows: {change, display} (change null = too few) */
export function divergingBars(body, width, o) {
  const vals = o.rows.map((r) => r.change).filter((v) => v != null)
  const lo = Math.min(0, ...vals), hi = Math.max(0, ...vals)
  const span = hi - lo || 1
  const zero = (-lo / span) * 100
  list(body, o.rows, (r) => {
    if (r.change == null) return [h('span', { class: 'bar-track' }, h('span', { class: 'bar-zero', style: { left: `${zero}%` } })),
      h('span', { class: 'bar-value muted' }, r.display ?? 'too few')]
    const w = (Math.abs(r.change) / span) * 100
    return [h('span', { class: 'bar-track' },
      h('span', { class: 'bar-zero', style: { left: `${zero}%` } }),
      h('span', { class: `bar ${r.change < 0 ? 'neg' : 'pos'}`, style: { left: `${r.change < 0 ? zero - w : zero}%`, width: `${Math.max(w, 0.4)}%` } })),
    h('span', { class: 'bar-value' }, r.display)]
  }, o)
  return { svg: () => listSvg(o.rows, width, (r, x0, w) => {
    const z = x0 + (zero / 100) * w
    const out = [h('line', { x1: z, x2: z, y1: 0, y2: 24, stroke: colour('var(--baseline)') })]
    if (r.change != null) {
      const bw = (Math.abs(r.change) / span) * w
      out.push(h('rect', { x: r.change < 0 ? z - bw : z, y: 5, width: Math.max(1, bw), height: 14, rx: 2,
        fill: colour(r.change < 0 ? 'var(--neg)' : 'var(--pos)') }))
    }
    return out
  }, o) }
}

/** Dumbbells: before -> after per item, one hue in two shades. rows: {before, after, display} */
export function dumbbells(body, width, o) {
  const max = Math.max(...o.rows.flatMap((r) => [r.before, r.after])) || 1
  const pos = (v) => (v / max) * 100
  list(body, o.rows, (r) => [
    h('span', { class: 'bar-track' },
      h('span', { class: 'dumb-line', style: { left: `${pos(Math.min(r.before, r.after))}%`, width: `${Math.abs(pos(r.after) - pos(r.before))}%` } }),
      h('span', { class: 'dumb-dot before', style: { left: `${pos(r.before)}%` } }),
      h('span', { class: 'dumb-dot after', style: { left: `${pos(r.after)}%` } })),
    h('span', { class: 'bar-value' }, r.display),
  ], o)
  return { svg: () => listSvg(o.rows, width, (r, x0, w) => [
    h('line', { x1: x0 + (r.before / max) * w, x2: x0 + (r.after / max) * w, y1: 12, y2: 12, stroke: colour('var(--before)'), 'stroke-width': 2 }),
    h('circle', { cx: x0 + (r.before / max) * w, cy: 12, r: 5, fill: colour('var(--before)') }),
    h('circle', { cx: x0 + (r.after / max) * w, cy: 12, r: 5, fill: colour('var(--after)') }),
  ], o) }
}

function listSvg(rows, width, marks, o) {
  const W = Math.max(520, Math.min(width, 900)), rowH = 26
  const labelW = Math.min(240, Math.max(...rows.map((r) => textWidth(r.label, 400, 13))) + 12)
  const valueW = Math.max(...rows.map((r) => textWidth(r.display ?? int(r.value), 650, 13))) + 10
  const trackW = W - labelW - valueW - 16
  const ink = colour('var(--ink)')
  return h('svg', { xmlns: 'http://www.w3.org/2000/svg', width: W, height: rows.length * rowH, viewBox: `0 0 ${W} ${rows.length * rowH}`,
    'font-family': FONT, 'font-size': 13, 'aria-label': o.title },
  rows.map((r, i) => h('g', { transform: `translate(0,${i * rowH})` },
    h('text', { x: 0, y: 16, fill: ink }, r.label),
    ...marks(r, labelW, trackW),
    h('text', { x: W, y: 16, 'text-anchor': 'end', 'font-weight': 650, fill: ink }, r.display ?? int(r.value)))))
}

// ------------------------------------------------------------------ word cloud
const SVG_NS = 'http://www.w3.org/2000/svg'
const MIN_FONT = 11, PAD = 3
function svgEl(tag, attrs, text) {
  const el = document.createElementNS(SVG_NS, tag)
  for (const [k, v] of Object.entries(attrs)) if (v != null) el.setAttribute(k, v)
  if (text != null) el.textContent = text
  return el
}

/** A word's ink box at 100px. The words are capitals, so the box hugs the letters. */
function inkBox(text, weight) {
  ctx2d ??= document.createElement('canvas').getContext('2d')
  ctx2d.font = `${weight} 100px ${FONT}`
  const m = ctx2d.measureText(text)
  return { left: m.actualBoundingBoxLeft, w: m.actualBoundingBoxLeft + m.actualBoundingBoxRight, adv: m.width,
    ascent: m.actualBoundingBoxAscent, h: m.actualBoundingBoxAscent + m.actualBoundingBoxDescent }
}

/** Each word starts its search at an angle fixed by its letters, so the same data always draws the same cloud. */
function startAngle(text) {
  let x = 7
  for (const c of text) x = (x * 31 + c.charCodeAt(0)) % 100003
  return (x % 628) / 100
}

const overlaps = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h

/** Place words largest first on an elliptical spiral from the centre. Words that would be smaller than
 * MIN_FONT are left out. Returns null if a word finds no room, unless keep is set: then the words that
 * fit are returned and the rest are left out. */
function spiral(items, W, H, scale, keep) {
  const aspect = W / H, out = []
  for (const it of items) {
    const f = scale * it.rel
    if (f < MIN_FONT) continue
    const w = (it.box.w * f) / 100 + 2 * PAD, h = (it.box.h * f) / 100 + 2 * PAD
    const t0 = startAngle(it.text)
    let spot = null, hit = null
    for (let t = 0, r = 0; r <= H; t += Math.min(0.5, 3 / Math.max(1, r)), r = 1.6 * t) {
      const b = { x: W / 2 + aspect * r * Math.cos(t + t0) - w / 2, y: H / 2 + r * Math.sin(t + t0) - h / 2, w, h }
      if (b.x < 0 || b.x + w > W || (hit && overlaps(hit, b))) continue
      hit = out.find((o) => overlaps(o, b))
      if (!hit) { spot = b; break }
    }
    if (spot) out.push(Object.assign(spot, { f, it }))
    else if (!keep) return null
  }
  return out
}

/**
 * wordCloud(body, width, {title, words: [{text, value, color, weight, href, say, tip: [{value, label}]}]})
 * Words sized by value, area-true (font size grows with the square root), placed largest first and all
 * horizontal. Words that would be drawn smaller than MIN_FONT are left out rather than enlarged, so sizes
 * stay true; the result's `shown` lists the words drawn. Tab enters the cloud and the arrow keys move
 * between words in rank order; each word's tooltip repeats what the table says about it.
 */
export function wordCloud(body, width, o) {
  const W = Math.max(280, width)
  const H = Math.round(Math.min(560, Math.max(300, W * 0.55)))
  const top = o.words[0]?.value || 1
  const all = o.words.map((w) => ({ ...w, rel: Math.sqrt(w.value / top), box: inkBox(w.text, w.weight) }))
  // The largest words fill about 38% of the area, the first no wider than 80% of it. Taking words in
  // order, stop at the first that this scale would draw too small to read: every smaller one is too.
  const cap = Math.min(120, (0.8 * W * 100) / (all[0]?.box.w || 1))
  let scale = cap, need = 0, k = 0
  for (const it of all) {
    const more = need + (it.box.w * it.box.h * it.rel ** 2) / 1e4
    const s = Math.min(cap, Math.sqrt((0.38 * W * H) / more))
    if (k && s * it.rel < MIN_FONT) break
    need = more; scale = s; k++
  }
  const items = all.slice(0, k)
  let placed = null
  for (let t = 0; t < 5 && !placed; t++) {
    placed = spiral(items, W, H, scale, false)
    if (!placed) scale *= 0.9
  }
  placed ??= spiral(items, W, H, scale, true)

  const minY = Math.min(...placed.map((p) => p.y)), Ht = Math.ceil(Math.max(...placed.map((p) => p.y + p.h)) - minY)
  const svg = svgEl('svg', { xmlns: SVG_NS, width: W, height: Ht, viewBox: `0 0 ${W} ${Ht}`, 'font-family': FONT, role: 'group',
    'aria-label': `${o.title}. Tab into the cloud, then use the arrow keys to move from word to word, largest first.` })
  const tip = h('div', { class: 'tip', hidden: true })
  const wrap = h('div', { class: 'cloud' }, svg, tip)
  const links = placed.map((p, i) => {
    const y = p.y - minY, size = +p.f.toFixed(1)
    const a = svgEl('a', { href: p.it.href, tabindex: i ? -1 : 0, 'aria-label': p.it.say, role: p.it.href ? null : 'img' })
    // textLength keeps each word the width it was laid out at, should another font stand in (an exported file).
    a.append(svgEl('rect', { x: p.x, y, width: p.w, height: p.h, rx: 3, fill: 'transparent' }),
      svgEl('text', { x: p.x + PAD + (p.it.box.left * p.f) / 100, y: y + PAD + (p.it.box.ascent * p.f) / 100,
        'font-size': size, 'font-weight': p.it.weight, fill: colour(p.it.color),
        textLength: +((p.it.box.adv * size) / 100).toFixed(1), lengthAdjust: 'spacingAndGlyphs' }, p.it.text))
    svg.append(a)
    return a
  })
  fill(body, wrap)

  function show(i) {
    const p = placed[i], sx = wrap.clientWidth / W, y = p.y - minY
    tipRows(tip, p.it.text, p.it.tip)
    tip.hidden = false
    tip.style.left = `${Math.max(0, Math.min((p.x + p.w / 2) * sx - tip.offsetWidth / 2, wrap.clientWidth - tip.offsetWidth))}px`
    const below = (y + p.h) * sx + 6
    tip.style.top = `${below + tip.offsetHeight > wrap.clientHeight ? Math.max(0, y * sx - tip.offsetHeight - 6) : below}px`
  }
  links.forEach((a, i) => {
    a.addEventListener('pointerenter', () => show(i))
    a.addEventListener('pointerleave', () => { if (document.activeElement !== a) tip.hidden = true })
    a.addEventListener('focus', () => {   // the word's own label is read out, so nothing is announced
      links.forEach((l, j) => l.setAttribute('tabindex', j === i ? 0 : -1))
      show(i)
    })
    a.addEventListener('blur', () => { tip.hidden = true })
  })
  svg.addEventListener('keydown', (e) => {
    const i = links.indexOf(document.activeElement)
    if (i < 0) return
    if (e.key === 'Escape') { tip.hidden = true; return }
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key]
    const j = step ? i + step : e.key === 'Home' ? 0 : e.key === 'End' ? links.length - 1 : null
    if (j == null) return
    e.preventDefault()
    links[Math.max(0, Math.min(links.length - 1, j))].focus()
  })
  /** For export: links that work from a saved file, without the page's keyboard wiring. */
  function exported() {
    const copy = svg.cloneNode(true)
    for (const a of copy.querySelectorAll('a')) {
      if (a.hasAttribute('href')) a.setAttribute('href', new URL(a.getAttribute('href'), location.href).href)
      a.removeAttribute('tabindex')
      a.removeAttribute('role')
    }
    return copy
  }
  return { svg: exported, shown: placed.map((p) => p.it) }
}
