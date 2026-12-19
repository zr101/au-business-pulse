// Word cloud: the words used most in new business names or company names over any run of whole weeks,
// each coloured by whether its share of new names moved clearly from the same weeks a year earlier.
import { wordCloud } from '../lib/charts.js'
import { figure } from '../lib/figure.js'
import { $, addDays, api, date, failed, fill, h, initPage, int, one, param, scrollToHash, setParams, signed, utc, weekRange } from '../lib/page.js'

const TOP = 100
const NARROW = 560        // below this width the cloud tries only the 60 largest words; the table keeps all 100
const PRESETS = { '1m': 4, '6m': 26, '12m': 52 }
const UP = 1.1, DOWN = 0.9 // coloured when the cautious end of the 95% range is at least 10% up or down
const UNIT = { bn: 'names', co: 'companies' }
const SERIES = { bn: 'business-name', co: 'company' }
const TREND = { up: 'More common', down: 'Less common', same: 'No clear change' }
const SAY = { up: 'more common than a year earlier', down: 'less common than a year earlier', same: 'no clear change from a year earlier' }
const COLOUR = { up: 'var(--word-up)', down: 'var(--word-down)', same: 'var(--word-same)' }

const valid = (s) => /^\d{4}-\d{2}-\d{2}$/.test(s ?? '') && !Number.isNaN(utc(s).getTime())
const r2 = (x, d) => (x == null ? null : +x.toFixed(d))
const state = {
  register: param('register') === 'co' ? 'co' : 'bn',
  range: Object.hasOwn(PRESETS, param('range') ?? '') ? param('range') : valid(param('from')) && valid(param('to')) ? 'custom' : '12m',
  from: param('from'), to: param('to'),
}

const monday = (iso) => addDays(iso, -((utc(iso).getUTCDay() + 6) % 7))

/** The Mondays of the first and last week to show, kept inside the register's series. */
function span(reg) {
  const last = addDays(reg.to, -6)
  if (state.range !== 'custom') {
    const first = addDays(last, -7 * (PRESETS[state.range] - 1))
    return { a: first < reg.from ? reg.from : first, b: last, moved: false }
  }
  const fit = (iso) => { const m = monday(iso); return m < reg.from ? reg.from : m > last ? last : m }
  const [x, y] = [state.from, state.to].sort()
  const a = fit(x), b = fit(y)
  return { a, b, moved: a !== monday(x) || b !== monday(y) }
}

/** Every week from the files that hold Mondays a..b: the recent file when it reaches back far enough.
 * Each file names its own columns, so a file from a newer publish than the index still adds up right. */
async function weeks(id, reg, a, b) {
  const files = a >= reg.recent_from ? [`${id}-recent`]
    : reg.years.filter((y) => y >= +a.slice(0, 4) && y <= +b.slice(0, 4)).map((y) => `${id}-${y}`)
  reg.pos ??= new Map(reg.words.map((w, i) => [w, i]))
  const out = new Map()
  for (const d of await Promise.all(files.map((f) => api(`cloud/${f}.json`)))) {
    const cols = d.words.map((w) => reg.pos.get(w) ?? -1)   // -1: a word newer than the index
    d.weeks.forEach((w, k) => out.set(w, { total: d.total[k], counts: d.counts[k], cols }))
  }
  return out
}

function total(map, a, b, n) {
  const s = new Float64Array(n)
  let all = 0
  for (let w = a; w <= b; w = addDays(w, 7)) {
    const d = map.get(w)
    if (!d) continue
    all += d.total
    for (let k = 0; k < d.counts.length; k++) if (d.cols[k] >= 0) s[d.cols[k]] += d.counts[k]
  }
  return { s, all }
}

/** The TOP words of the period, with their change in share from a year earlier when there is one.
 * phi widens the ranges by how much more each register's weekly word counts vary than chance alone. */
function rank(words, cur, prev, phi = 1) {
  if (!cur.all) return []
  const top = [...words.keys()].filter((i) => cur.s[i] > 0).sort((i, j) => cur.s[j] - cur.s[i] || i - j).slice(0, TOP)
  return top.map((i, k) => {
    const n = cur.s[i]
    const r = { word: words[i], rank: k + 1, names: n, per10k: r2((n / cur.all) * 1e4, 2) }
    if (!prev?.all) return r
    const p = prev.s[i]
    // log rate ratio with a 95% interval, as for the rising and falling words
    const lr = Math.log(((n + 0.5) / cur.all) / ((p + 0.5) / prev.all)), se = Math.sqrt(phi * (1 / (n + 0.5) + 1 / (p + 0.5)))
    const lo = Math.exp(lr - 1.96 * se), hi = Math.exp(lr + 1.96 * se)
    const trend = lo >= UP ? 'up' : hi <= DOWN ? 'down' : 'same'
    return Object.assign(r, { prev: p, change: p ? r2((n / cur.all) / (p / prev.all) - 1, 4) : null,
      low: r2(lo - 1, 4), high: r2(hi - 1, 4), trend, colour: TREND[trend] })
  })
}

const signed0 = (v) => (v == null ? 'new' : signed(v, 0))

async function main() {
  await initPage()
  const idx = await api('cloud/index.json')
  await document.fonts.load("700 100px 'Schibsted Grotesk Variable'").catch(() => null)  // measure the real letters
  const linkable = new Set(idx.registers.bn.words)
  const f = figure($('[data-slot="cloud"]'), { id: 'word-cloud', title: 'Word cloud' })
  const fromEl = $('#from'), toEl = $('#to')
  let latest = 0 // only the newest choice may draw, whichever files arrive first

  const sync = () => document.querySelectorAll('[data-control]').forEach((seg) => seg.querySelectorAll('button')
    .forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.value === state[seg.dataset.control]))))
  for (const seg of document.querySelectorAll('[data-control]')) {
    seg.addEventListener('click', (e) => {
      const b = e.target.closest('button')
      if (!b || b.dataset.value === state[seg.dataset.control]) return
      state[seg.dataset.control] = b.dataset.value
      update()
    })
  }
  $('[data-dates]').addEventListener('submit', (e) => {
    e.preventDefault()
    if (!valid(fromEl.value) || !valid(toEl.value)) return
    Object.assign(state, { range: 'custom', from: fromEl.value, to: toEl.value })
    update()
  })

  async function update() {
    const seq = ++latest
    const id = state.register, reg = idx.registers[id], unit = UNIT[id]
    const { a, b, moved } = span(reg)
    const end = addDays(b, 6), pa = addDays(a, -364), pb = addDays(b, -364)
    const compare = pa >= reg.from
    const n = Math.round((utc(b) - utc(a)) / 6048e5) + 1
    sync()
    setParams(state.range === 'custom' ? { register: id === 'bn' ? null : id, range: null, from: a, to: end }
      : { register: id === 'bn' ? null : id, range: state.range === '12m' ? null : state.range, from: null, to: null })
    Object.assign(fromEl, { min: reg.from, max: reg.to, value: a })
    Object.assign(toEl, { min: reg.from, max: reg.to, value: end })
    fill($('[data-range]'), 'Showing ', h('b', null, weekRange(a, end)), `, ${n} week${n > 1 ? 's' : ''}`,
      compare ? [', against ', h('b', null, weekRange(pa, addDays(pb, 6)))] : null,
      moved ? `. The ${SERIES[id]} series runs from ${date(reg.from)} to ${date(reg.to)}, so the dates moved to fit.` : '.')

    f.loading(true)
    let map
    try {
      map = await weeks(id, reg, compare ? pa : a, b)
    } catch (err) {
      if (seq === latest) { f.loading(false); failed(f.body, err); f.note(`Sorry, these weeks could not be loaded: ${err.message}.`) }
      return
    }
    if (seq !== latest) return
    f.loading(false)
    const cur = total(map, a, b, reg.words.length), prev = compare ? total(map, pa, pb, reg.words.length) : null
    const rows = rank(reg.words, cur, prev, reg.dispersion)
    const title = `Words in new ${id === 'co' ? 'company names' : 'business names'}, ${weekRange(a, end)}`
    f.title(title)
      .sub(`The ${rows.length} words used most in the ${int(cur.all)} ${id === 'co' ? 'companies' : 'business names'} registered in `
        + `${n > 1 ? `these ${n} weeks` : 'this week'}. The bigger the word, the more ${unit} used it.`)
      .legend(compare ? Object.entries(TREND).map(([k, label]) => ({ label: k === 'same' ? label : `${label} than a year earlier`, color: COLOUR[k], kind: 'rect' })) : null)

    const words = rows.map((r) => ({
      text: r.word, value: r.names, href: linkable.has(r.word) ? `names.html?word=${encodeURIComponent(r.word)}` : null,
      color: compare ? COLOUR[r.trend] : 'var(--ink)', weight: !compare ? 640 : r.trend === 'same' ? 520 : 740,
      tip: [{ value: int(r.names), label: unit }, { value: one(r.per10k), label: `per 10,000 new ${unit}` },
        ...(compare ? [{ value: int(r.prev), label: `${unit}, a year earlier` }, { value: signed0(r.change), label: 'change in share' }] : [])],
      say: `${r.word}: ${int(r.names)} ${unit}, ${one(r.per10k)} per 10,000${compare ? `; ${SAY[r.trend]}, ${signed0(r.change)} in share` : ''}`,
    }))
    const why = compare
      ? `Colour compares each word's share of new ${unit} with the same weeks a year earlier: blue words are at least 10% more common, `
        + 'red words at least 10% less common, at the cautious end of the 95% range. Grey words show no clear change: they moved less, '
        + 'or too few names used them to tell.'
      : `No colours: the same weeks a year earlier would start before the ${SERIES[id]} series does, on ${date(reg.from)}.`
    const provisional = end >= idx.provisional_from ? ' The latest two weeks are provisional.' : ''
    f.note(`${why}${provisional}`)            // what the table needs; the cloud adds what it drew
    f.draw((body, width) => {
      if (!words.length) {
        fill(body, h('p', { class: 'empty' }, 'No listed word was used in these weeks.'))
        return null
      }
      const out = wordCloud(body, width, { title, words: words.slice(0, width < NARROW ? 60 : words.length) })
      const left = out.shown.length < words.length
        ? ` The cloud shows ${out.shown.length} of the ${words.length} words, leaving out those too small to read; the table lists all of them.` : ''
      const own = out.shown.filter((w) => !w.href).length
      const link = ` Select a word to see it over time on Name trends${own ? ` (${own === 1 ? 'one word it does not track is' : `${own} words it does not track are`} not linked)` : ''}.`
      if (!body.hidden) f.note(`${why}${provisional}${left}${link}`)
      return out
    })
    f.data({
      columns: [{ key: 'word', label: 'Word' }, { key: 'rank', label: 'Rank', num: true },
        { key: 'names', label: id === 'co' ? 'Companies' : 'Names', num: true, format: int },
        { key: 'per10k', label: 'Per 10,000', num: true, format: one },
        ...(compare ? [{ key: 'prev', label: 'A year earlier', num: true, format: int },
          { key: 'change', label: 'Change in share', num: true, format: signed0 },
          { key: 'low', label: 'Change, low', num: true, format: signed0 }, { key: 'high', label: 'Change, high', num: true, format: signed0 },
          { key: 'colour', label: 'Colour' }] : [])],
      rows,
    })
  }
  await update()
}
main().then(scrollToHash).catch((e) => failed($('[data-slot="cloud"]'), e))
