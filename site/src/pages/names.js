// Name trends: any word's share of new business names since 2012, rising and falling words, themes.
import { dumbbells, lineChart } from '../lib/charts.js'
import { figure } from '../lib/figure.js'
import { $, api, date, failed, fill, h, initPage, int, month, one, param, scrollToHash, setParams, utc } from '../lib/page.js'

const COLOURS = ['var(--series-1)', 'var(--series-2)', 'var(--series-3)']
const SUGGEST = ['AI', 'PADEL', 'MATCHA', 'PEPTIDES', 'AGENTIC', 'NDIS', 'VAPE', 'CRYPTO', 'PICKLEBALL', 'SOLAR']
const iso = (d) => d.toISOString().slice(0, 10)
const rate = (v) => (v == null ? '—' : v === 0 ? '0' : v < 10 ? one(v) : int(v))
const shardOf = (w) => (/^[A-Z]/.test(w) ? w[0] : '0')
const parse = (text) => [...new Set(text.toUpperCase().split(',').map((w) => w.trim()).filter(Boolean))].slice(0, 3)
const quoted = (ws) => ws.map((w) => `“${w}”`).join(ws.length > 2 ? ', ' : ' and ').replace(/, ([^,]*)$/, ' and $1')
const yearNote = (idx, y) => (idx.partial[y] ? ` (${idx.partial[y].split(' ')[0]} ${date(idx.partial[y].split(' ')[1])})` : '')

function search(idx, onWords) {
  const form = $('[data-search]'), input = $('#word'), list = $('#wordlist')
  input.addEventListener('input', () => {
    const token = input.value.split(',').pop().trim().toUpperCase()
    const head = input.value.includes(',') ? `${input.value.slice(0, input.value.lastIndexOf(',') + 1)} ` : ''
    fill(list, token.length < 1 ? [] : idx.words.filter((w) => w.startsWith(token)).slice(0, 25)
      .map((w) => h('option', { value: `${head}${w}` })))
  })
  form.addEventListener('submit', (e) => {
    e.preventDefault()
    onWords(parse(input.value))
  })
  const known = new Set(idx.words)
  fill($('[data-chips]'), SUGGEST.filter((w) => known.has(w)).map((w) => h('li', null,
    h('button', { type: 'button', onclick: () => { input.value = w; onWords([w]) } }, w))))
}

function wordCharts(idx) {
  const grid = h('div', { class: 'cols' })
  $('[data-slot="word"]').append(grid)
  const yearly = figure(grid, { id: 'word-yearly', title: '' })
  const monthly = figure(grid, { id: 'word-monthly', title: '' })
  const known = new Set(idx.words)
  const status = $('[data-search-status]')
  let latest = 0 // only the newest lookup may draw, whichever word's file arrives first

  return async function show(words) {
    const seq = ++latest
    const ok = words.filter((w) => known.has(w)), missing = words.filter((w) => !known.has(w))
    fill(status, missing.length ? `${quoted(missing)} ${missing.length > 1 ? 'are' : 'is'} not in the word list: a word must be a single whole word `
      + `that appears in at least ${idx.min_names_in_a_year} business names, from at least ${idx.min_holders_in_a_year} different holders, `
      + 'in some year since 2012.' : '')
    yearly.root.hidden = monthly.root.hidden = !ok.length
    if (!ok.length) return
    $('#word').value = ok.join(', ')
    setParams({ word: ok.join(',') })
    yearly.loading(true); monthly.loading(true)
    const shards = Object.fromEntries(await Promise.all([...new Set(ok.map(shardOf))].map((k) => api(`words/${k}.json`).then((d) => [k, d]))))
    if (seq !== latest) return
    yearly.loading(false); monthly.loading(false)
    const got = ok.map((w, i) => ({ word: w, d: shards[shardOf(w)][w], colour: COLOURS[i] }))
    const legend = got.length > 1 ? got.map((g) => ({ label: g.word, color: g.colour })) : null

    const yx = idx.years.map((y) => utc(`${y}-01-01`))
    const ys = got.map((g) => ({ label: g.word, color: g.colour, values: g.d.y.map((n, i) => (idx.year_totals[i] ? (n / idx.year_totals[i]) * 1e4 : null)) }))
    const yt = `${quoted(ok)}, each year`
    yearly.title(yt).sub('New business names containing the word, per 10,000 new names. The first and latest years are part-years.').legend(legend)
    yearly.draw((body, width) => lineChart(body, width, {
      title: yt, x: yx, series: ys, height: 260, endValue: true, valueFormat: rate,
      xTickFormat: (d) => String(d.getUTCFullYear()), xTicks: 8, xFormat: (d) => `${d.getUTCFullYear()}${yearNote(idx, d.getUTCFullYear())}`,
      extra: (i) => got.map((g) => ({ value: int(g.d.y[i]), label: `names with ${g.word}` })),
      announce: (t) => { yearly.status.textContent = t },
    }))
    yearly.data({
      columns: [{ key: 'year', label: 'Year' }, { key: 'all', label: 'All new business names', num: true, format: int },
        ...got.flatMap((g) => [{ key: `${g.word}_names`, label: `${g.word}: names`, num: true, format: int },
          { key: `${g.word}_per10k`, label: `${g.word}: per 10,000`, num: true, format: one }])],
      rows: idx.years.map((y, i) => Object.assign({ year: `${y}${yearNote(idx, y)}`, all: idx.year_totals[i] },
        ...got.map((g, j) => ({ [`${g.word}_names`]: g.d.y[i], [`${g.word}_per10k`]: ys[j].values[i] })))),
    })

    const mx = idx.months.map(utc)
    const ms = got.map((g) => ({ label: g.word, color: g.colour, values: g.d.m.map((n, i) => (idx.month_totals[i] ? (n / idx.month_totals[i]) * 1e4 : null)) }))
    const mt = `${quoted(ok)}, each month`
    monthly.title(mt).sub(`Per 10,000 new business names, the last ${idx.months.length} complete months.`).legend(legend)
    monthly.draw((body, width) => lineChart(body, width, {
      title: mt, x: mx, series: ms, height: 260, endValue: true, valueFormat: rate, xFormat: (d) => month(iso(d)),
      extra: (i) => got.map((g) => ({ value: int(g.d.m[i]), label: `names with ${g.word}` })),
      announce: (t) => { monthly.status.textContent = t },
    }))
    monthly.data({
      columns: [{ key: 'month', label: 'Month' }, { key: 'all', label: 'All new business names', num: true, format: int },
        ...got.flatMap((g) => [{ key: `${g.word}_names`, label: `${g.word}: names`, num: true, format: int },
          { key: `${g.word}_per10k`, label: `${g.word}: per 10,000`, num: true, format: one }])],
      rows: idx.months.map((m, i) => Object.assign({ month: m, all: idx.month_totals[i] },
        ...got.map((g, j) => ({ [`${g.word}_names`]: g.d.m[i], [`${g.word}_per10k`]: ms[j].values[i] })))),
    })
  }
}

function risingFalling(r) {
  const [a, b] = r.window
  const grid = h('div', { class: 'cols' })
  $('[data-slot="rising"]').append(grid)
  const legend = [{ label: 'A year earlier', color: 'var(--before)', kind: 'dot' }, { label: 'Last 13 weeks', color: 'var(--after)', kind: 'dot' }]
  for (const [key, title] of [['rising', 'Rising'], ['falling', 'Falling']]) {
    const rows = r[key].slice(0, 20).map((w) => ({
      label: w.word, href: `?word=${encodeURIComponent(w.word)}`, before: w.per_10k_year_ago, after: w.per_10k,
      display: `${one(w.per_10k_year_ago)} → ${one(w.per_10k)}`, names: w.names, names_year_ago: w.names_year_ago,
      holders: w.holders, low: w.ratio_low, high: w.ratio_high,
      tip: [{ value: int(w.names), label: 'names, last 13 weeks' }, { value: int(w.names_year_ago), label: 'names, a year earlier' },
        { value: `×${one(w.ratio_low)} to ×${one(w.ratio_high)}`, label: 'likely change (95% range)' }],
    }))
    const t = `${title} words`
    const f = figure(grid, {
      id: `names-${key}`, title: t, legend,
      sub: `Per 10,000 new business names, ${date(a)} to ${date(b)}, against a year earlier. In at least ${r.min_names} names from `
        + `${r.min_holders} or more different holders, ranked by the cautious end of the likely change.`,
    })
    f.draw((body, width) => dumbbells(body, width, { title: t, rows }))
    f.data({
      columns: [{ key: 'label', label: 'Word' }, { key: 'names_year_ago', label: 'Names, a year earlier', num: true, format: int },
        { key: 'names', label: 'Names, last 13 weeks', num: true, format: int },
        { key: 'before', label: 'Per 10k, a year earlier', num: true, format: one }, { key: 'after', label: 'Per 10k, last 13 weeks', num: true, format: one },
        { key: 'low', label: 'Change, low', num: true, format: one }, { key: 'high', label: 'Change, high', num: true, format: one }],
      rows,
    })
  }
}

function themes(t, known) {
  const slot = $('[data-slot="themes"]')
  const x = t.years.map((y) => utc(`${y}-01-01`))
  for (const th of t.themes) {
    const values = th.yearly.map((n, i) => (t.year_totals[i] ? (n / t.year_totals[i]) * 1e4 : null))
    const title = th.label
    const f = figure(slot, { id: `theme-${th.id}`, title, sub: `Names containing ${th.words.join(', ')}; per 10,000 new names, each year.` })
    const look = th.words.filter((w) => known.has(w)).slice(0, 3)
    if (look.length) f.note(h('a', { href: `?word=${encodeURIComponent(look.join(','))}` }, 'Look up by word'))
    f.draw((body, width) => lineChart(body, width, {
      title, x, height: 150, series: [{ label: 'Per 10,000 names', values, color: 'var(--series-1)' }], endValue: true,
      valueFormat: rate, xTickFormat: (d) => String(d.getUTCFullYear()), xTicks: 3, yTicks: 2,
      xFormat: (d) => `${d.getUTCFullYear()}${yearNote(t, d.getUTCFullYear())}`,
      extra: (i) => [{ value: int(th.yearly[i]), label: 'names' }], announce: (s) => { f.status.textContent = s },
    }))
    f.data({
      columns: [{ key: 'year', label: 'Year' }, { key: 'names', label: 'Names', num: true, format: int },
        { key: 'per10k', label: 'Per 10,000', num: true, format: one }],
      rows: t.years.map((y, i) => ({ year: `${y}${yearNote(t, y)}`, names: th.yearly[i], per10k: values[i] })),
    })
  }
}

async function main() {
  await initPage()
  const [idx, rising, th] = await Promise.all([api('words/index.json'), api('words_rising.json'), api('themes.json')])
  const show = wordCharts(idx)
  search(idx, show)
  await show(parse(param('word') || 'AI'))
  risingFalling(rising)
  themes(th, new Set(idx.words))
}
main().then(scrollToHash).catch((e) => failed($('[data-slot="word"]'), e))
