// Industries: change from a year earlier and the mix, for either register, with one industry over time.
import { divergingBars, lineChart, rankBars } from '../lib/charts.js'
import { figure } from '../lib/figure.js'
import { $, api, change, date, failed, fill, h, initPage, int, month, one, param, pct, scrollToHash, setParams, signed, utc } from '../lib/page.js'

const MIN = 50
const state = {
  register: param('register') === 'co' ? 'co' : 'bn',
  level: param('level') === 'divisions' ? 'divisions' : 'categories',
  window: param('window') === 'w52' ? 'w52' : 'w13',
  cat: param('cat'),
}
const iso = (d) => d.toISOString().slice(0, 10)
const rate = (v) => (v == null ? '—' : v === 0 ? '0' : v < 10 ? one(v) : int(v))
const weeks = () => (state.window === 'w13' ? 13 : 52)
const unit = () => (state.register === 'co' ? 'companies' : 'names')

function controls(onChange) {
  for (const seg of document.querySelectorAll('[data-control]')) {
    const key = seg.dataset.control
    const sync = () => seg.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.value === state[key])))
    seg.addEventListener('click', (e) => {
      const b = e.target.closest('button')
      if (!b || b.dataset.value === state[key]) return
      state[key] = b.dataset.value
      sync()
      onChange()
    })
    sync()
  }
}

const detailLink = (id) => `?${new URLSearchParams({ register: state.register, window: state.window, cat: id })}#detail`

function renderChange(ind, f) {
  const r = ind.registers[state.register], w = state.window, pw = `${w}_prev`, [a, b] = ind.windows[w]
  const byIndustry = state.level === 'categories'
  const rows = r[state.level].map((c) => {
    const ok = c[w] >= MIN && c[pw] >= MIN
    const ch = ok ? change(c[w], c[pw]) : null
    return {
      label: c.name, href: byIndustry ? detailLink(c.id) : null, change: ch, display: ok ? signed(ch, 0) : 'too few',
      now: c[w], before: c[pw],
      tip: [{ value: int(c[w]), label: `${unit()}, last ${weeks()} weeks` }, { value: int(c[pw]), label: 'a year earlier' }],
    }
  }).sort((p, q) => (q.change ?? -Infinity) - (p.change ?? -Infinity) || q.now - p.now)
  const title = `${r.label}: change from a year earlier, by ${byIndustry ? 'industry' : 'ABS division'}`
  f.title(title).sub(`Registered ${date(a)} to ${date(b)}, against the same ${weeks()} weeks a year earlier. `
    + `All ${r.label.toLowerCase()}: ${signed(change(r.total[w], r.total[pw]))}. `
    + `Fewer than ${MIN} ${unit()} in either period is too few to compare.`)
  f.draw((body, width) => divergingBars(body, width, { title, rows }))
  f.data({
    columns: [{ key: 'label', label: byIndustry ? 'Industry' : 'Division' },
      { key: 'now', label: `Last ${weeks()} weeks`, num: true, format: int },
      { key: 'before', label: 'A year earlier', num: true, format: int },
      { key: 'change', label: 'Change', num: true, format: (v) => signed(v) }],
    rows,
  })
}

function renderMix(ind, f) {
  const r = ind.registers[state.register], w = state.window, total = r.classified[w]
  const byIndustry = state.level === 'categories'
  const rows = r[state.level].map((c) => ({
    label: c.name, href: byIndustry ? detailLink(c.id) : null, value: total ? c[w] / total : 0,
    display: pct(total ? c[w] / total : 0, 1), names: c[w],
    tip: [{ value: int(c[w]), label: `${unit()}, last ${weeks()} weeks` }],
  })).sort((p, q) => q.value - p.value)
  const title = `Share of classified ${r.label.toLowerCase()}, by ${byIndustry ? 'industry' : 'ABS division'}`
  f.title(title).sub(`Last ${weeks()} weeks. Shares of the ${int(total)} ${unit()} our rules could place in an industry, not of all ${unit()}.`)
  f.draw((body, width) => rankBars(body, width, { title, rows }))
  f.data({
    columns: [{ key: 'label', label: byIndustry ? 'Industry' : 'Division' },
      { key: 'names', label: `New ${unit()}, last ${weeks()} weeks`, num: true, format: int },
      { key: 'value', label: `Share of classified ${unit()}`, num: true, format: (v) => pct(v, 1) }],
    rows,
  })
}

function renderCoverage(ind, cls) {
  const r = ind.registers[state.register], c = cls.coverage_last_52_weeks[state.register]
  const g = cls.gold.company
  const noun = r.label.toLowerCase()
  fill($('[data-slot="coverage"]'),
    h('p', null, `Our rules placed ${pct(c.share, 0)} of the ${noun} registered in the last 52 weeks in an industry `
      + `(${int(c.classified)} of ${int(c.names)}). The rest have names that don't say what the business does, `
      + 'and stay unclassified rather than guessed.'),
    g ? h('p', null, `On ${int(g.category.predicted)} held-out names labelled blind, ${pct(g.category.precision, 0)} of the `
      + `industries the rules gave were right (95% range ${pct(g.category.precision_ci[0], 0)} to ${pct(g.category.precision_ci[1], 0)}). `,
    h('a', { href: 'methods.html#accuracy' }, 'How accuracy is measured'), '.') : null,
    h('h3', null, 'Counted separately'),
    h('p', null, 'Some names describe a legal arrangement rather than a trade. They are kept out of the industry shares.'),
    h('div', { class: 'table-wrap' }, h('table', { class: 'data-table' },
      h('thead', null, h('tr', null, h('th', { scope: 'col' }, 'Structure'), h('th', { scope: 'col', class: 'num' }, 'Last 13 weeks'),
        h('th', { scope: 'col', class: 'num' }, 'A year earlier'), h('th', { scope: 'col', class: 'num' }, 'Last 52 weeks'))),
      h('tbody', null, Object.values(r.structural).map((s) => h('tr', null, h('th', { scope: 'row' }, s.name),
        h('td', { class: 'num' }, int(s.w13)), h('td', { class: 'num' }, int(s.w13_prev)), h('td', { class: 'num' }, int(s.w52))))))))
}

function detail(ind) {
  const slot = $('[data-slot="detail"]')
  const select = h('select', { class: 'select', id: 'pick-industry' })
  fill($('[data-slot="pick"]'), h('div', { class: 'control' },
    h('label', { class: 'control-label', for: 'pick-industry' }, 'Industry'), select))
  const yearly = figure(slot, { id: 'industry-yearly', title: '' })
  const monthly = figure(slot, { id: 'industry-monthly', title: '' })
  const words = figure(slot, { id: 'industry-words', title: '' })
  select.addEventListener('change', () => {
    state.cat = select.value
    setParams({ cat: state.cat })
    render()
  })

  function render() {
    const r = ind.registers[state.register]
    const cats = [...r.categories].sort((p, q) => p.name.localeCompare(q.name))
    let c = cats.find((x) => x.id === state.cat)
    if (!c) c = [...cats].sort((p, q) => q.w52 - p.w52)[0]
    fill(select, cats.map((x) => h('option', { value: x.id, selected: x.id === c.id }, x.name)))
    const noun = r.label.toLowerCase()

    yearly.root.hidden = !r.yearly
    if (r.yearly) {
      const y = r.yearly, x = y.years.map((v) => utc(`${v}-01-01`))
      const values = y.categories[c.id].map((n, i) => (y.total[i] ? (n / y.total[i]) * 1e4 : null))
      const note = (yr) => (y.partial[yr] ? ` (${y.partial[yr].split(' ')[0]} ${date(y.partial[yr].split(' ')[1])})` : '')
      const title = `${c.name}: per 10,000 new ${noun}, each year since 2012`
      yearly.title(title).sub('Business names whose words place them in this industry, as a share of every new business name. '
        + 'The first and latest years are part-years.')
      yearly.draw((body, width) => lineChart(body, width, {
        title, x, height: 230, series: [{ label: 'Per 10,000 names', values, color: 'var(--series-1)' }], endValue: true,
        valueFormat: rate, xTickFormat: (d) => String(d.getUTCFullYear()), xTicks: 8,
        xFormat: (d) => `${d.getUTCFullYear()}${note(d.getUTCFullYear())}`,
        extra: (i) => [{ value: int(y.categories[c.id][i]), label: 'names' }],
        announce: (t) => { yearly.status.textContent = t },
      }))
      yearly.data({
        columns: [{ key: 'year', label: 'Year' }, { key: 'names', label: 'Names', num: true, format: int },
          { key: 'all', label: 'All new business names', num: true, format: int },
          { key: 'per10k', label: 'Per 10,000', num: true, format: one }],
        rows: y.years.map((yr, i) => ({ year: `${yr}${note(yr)}`, names: y.categories[c.id][i], all: y.total[i], per10k: values[i] })),
      })
    }

    const m = r.monthly, mx = m.months.map(utc)
    const mc = m.categories[c.id] ?? m.months.map(() => 0) // categories with no names in the window are left out
    const mv = mc.map((n, i) => (m.total[i] ? (n / m.total[i]) * 1e4 : null))
    const mtitle = `${c.name}: per 10,000 new ${noun}, each month`
    monthly.title(mtitle).sub(`The last ${m.months.length} complete months.`)
    monthly.draw((body, width) => lineChart(body, width, {
      title: mtitle, x: mx, height: 230, series: [{ label: `Per 10,000 ${unit()}`, values: mv, color: 'var(--series-1)' }],
      endValue: true, valueFormat: rate, xFormat: (d) => month(iso(d)),
      extra: (i) => [{ value: int(mc[i]), label: unit() }],
      announce: (t) => { monthly.status.textContent = t },
    }))
    monthly.data({
      columns: [{ key: 'month', label: 'Month' }, { key: 'names', label: `New ${unit()}`, num: true, format: int },
        { key: 'all', label: `All new ${noun}`, num: true, format: int }, { key: 'per10k', label: 'Per 10,000', num: true, format: one }],
      rows: m.months.map((mm, i) => ({ month: mm, names: mc[i], all: m.total[i], per10k: mv[i] })),
    })

    const wtitle = `The words that placed ${noun} in ${c.name}`
    const rows = c.top_keywords.map(([k, n]) => ({ label: k, value: n, display: int(n) }))
    const floor = state.register === 'bn'
      ? `${ind.min_keyword_names} or more names from ${ind.min_keyword_holders} or more different holders`
      : `${ind.min_keyword_names} or more companies`
    words.title(wtitle).sub(`The most common deciding words, last 52 weeks. A word is shown once ${floor} used it.`)
      .note('The full keyword list is in ',
      h('a', { href: 'https://github.com/zr101/au-business-pulse/blob/main/rules/industry_rules.yaml' }, 'the open rules file'),
      '. Suggest a fix by pull request.')
    words.draw((body, width) => {
      if (rows.length) return rankBars(body, width, { title: wtitle, rows })
      fill(body, h('p', { class: 'empty' }, `No deciding word was used by ${floor} in this industry in the last 52 weeks.`))
      return null
    })
    words.data({ columns: [{ key: 'label', label: 'Word' }, { key: 'value', label: 'Names', num: true, format: int }], rows })
  }
  return render
}

async function main() {
  await initPage()
  const [ind, cls] = await Promise.all([api('industries.json'), api('classifier.json')])
  const changeFig = figure($('[data-slot="change"]'), { id: 'industry-change', title: '' })
  const mixFig = figure($('[data-slot="mix"]'), { id: 'industry-mix', title: '' })
  const renderDetail = detail(ind)
  const render = () => {
    setParams({ register: state.register === 'bn' ? null : state.register, level: state.level === 'categories' ? null : state.level,
      window: state.window === 'w13' ? null : state.window })
    renderChange(ind, changeFig)
    renderMix(ind, mixFig)
    renderCoverage(ind, cls)
    renderDetail()
  }
  controls(render)
  render()
}
main().then(scrollToHash).catch((e) => failed($('[data-slot="change"]'), e))
