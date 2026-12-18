// This week: the headline, five tiles, weekly lines for both registers, industry movers, words.
import { divergingBars, dumbbells, lineChart, sparkline } from '../lib/charts.js'
import { figure } from '../lib/figure.js'
import {
  $, addDays, api, change, copyText, date, failed, fill, h, initPage, int, MINUS, month, one, pct, scrollToHash, signed, SITE, utc,
  weekRange,
} from '../lib/page.js'

const LABEL = {
  bn_registrations: 'New business names',
  co_registrations: 'New companies',
  abn_new: 'New ABNs',
  bn_cancellations: 'Business names cancelled',
  co_deregistrations: 'Companies deregistered',
}
const iso = (d) => d.toISOString().slice(0, 10)
const weekOf = (d) => `Week of ${weekRange(iso(d), addDays(iso(d), 6))}`
const plus = (n) => (n > 0 ? '+' : n < 0 ? MINUS : '') + int(Math.abs(n))
const cap = (s) => s.charAt(0).toUpperCase() + s.slice(1)
const MOVER_MIN = 100

function headline(week) {
  const t = Object.fromEntries(week.tiles.map((x) => [x.id, x]))
  const w = week.week, [from, to] = week.compare.current
  fill($('[data-kicker]'), `Week of ${weekRange(w.start, w.end)}`)
  fill($('[data-headline]'),
    `${int(t.bn_registrations.week)} new business names and ${int(t.co_registrations.week)} new companies in the week to ${date(w.end)}`)
  const way = (c) => {
    const s = c == null ? null : pct(Math.abs(c), 1)
    return s == null || s === pct(0, 1) ? 'about the same as' : `${s} ${c > 0 ? 'higher than' : 'lower than'}`
  }
  fill($('[data-lede]'), `Over the four weeks from ${date(from)} to ${date(to)}, business-name registrations were `,
    h('strong', null, way(t.bn_registrations.change)), ' the same weeks a year earlier, and company registrations were ',
    h('strong', null, way(t.co_registrations.change)), ' them.')
  if (week.compare.holiday) {
    const el = $('[data-holiday]')
    el.hidden = false
    fill(el, 'These weeks include the Christmas and New Year break, when registrations dip; compare with care.')
  }
}

function tiles(week, bn, co) {
  const at = (s) => s.weeks.indexOf(week.week.start) + 1
  const spark = {
    bn_registrations: bn.registrations.slice(0, at(bn)), bn_cancellations: bn.cancellations.slice(0, at(bn)),
    co_registrations: co.registrations.slice(0, at(co)), co_deregistrations: co.deregistrations.slice(0, at(co)),
  }
  fill($('[data-tiles]'), week.tiles.map((t, i) => h('div', { class: 'tile reveal', style: { '--i': i } },
    h('p', { class: 'tile-label' }, LABEL[t.id]),
    t.status === 'pending'
      ? [h('p', { class: 'tile-value pending' }, `First count after ${date(t.first_flow_expected)}`),
        h('p', { class: 'tile-note' }, 'Counted by comparing one weekly ABN extract with the next. ', cap(t.note), '.')]
      : [h('p', { class: 'tile-value' }, int(t.week)),
        h('p', { class: 'tile-delta' }, t.change == null
          ? h('span', null, t.comparison_from ? `Year-on-year comparison from ${date(t.comparison_from)}` : 'No comparison yet')
          : [signed(t.change), h('span', null, ' last 4 weeks vs a year earlier')]),
        t.super_trustee ? h('p', { class: 'tile-note' }, `Including ${int(t.super_trustee)} super-fund trustee companies`) : null,
        t.note ? h('p', { class: 'tile-note' }, `${cap(t.note)}.`) : null,
        spark[t.id] ? sparkline(spark[t.id].slice(-12)) : null])))
}

/** The latest 52 weeks of one weekly series against the same weeks a year earlier (364 days back). */
function yearOnYear(slot, s, values, week, o) {
  const end = s.weeks.indexOf(week.week.start), from = Math.max(0, end - 51)
  const x = s.weeks.slice(from, end + 1).map(utc)
  const now = values.slice(from, end + 1)
  const ago = now.map((_, k) => (from + k - 52 >= 0 ? values[from + k - 52] : null))
  const series = [{ label: 'Latest 52 weeks', values: now, color: 'var(--series-1)' },
    { label: 'A year earlier', values: ago, color: 'var(--context)', width: 1.5 }]
  const f = figure(slot, { id: o.id, title: o.title, sub: o.sub, legend: series.map((v) => ({ label: v.label, color: v.color })) })
  f.draw((body, width) => lineChart(body, width, {
    title: o.title, x, series, height: 240, xFormat: weekOf, announce: (t) => { f.status.textContent = t },
    band: { from: utc(s.provisional_from), to: x[x.length - 1], label: 'Provisional' },
    extra: (i) => [ago[i] ? { value: signed(change(now[i], ago[i])), label: 'change' } : null, ...(o.extra ? o.extra(from + i) : [])]
      .filter(Boolean),
  }))
  f.data({
    columns: [{ key: 'week', label: 'Week starting' }, { key: 'now', label: 'Registered', num: true, format: int },
      { key: 'ago', label: 'Same week a year earlier', num: true, format: int }],
    rows: x.map((d, i) => ({ week: iso(d), now: now[i], ago: ago[i] })),
  })
}

function namesCharts(bn, monthly, week) {
  const slot = $('[data-slot="bn"]')
  yearOnYear(slot, bn, bn.registrations, week, {
    id: 'bn-weekly', title: 'New business names each week',
    sub: 'Monday-to-Sunday weeks, against the same weeks a year earlier.',
  })
  const x = monthly.months.map(utc)
  const title = 'Registered and cancelled each month since 2012'
  const series = [{ label: 'Registered', values: monthly.bn_registrations, color: 'var(--series-1)' },
    { label: 'Cancelled', values: monthly.bn_cancellations, color: 'var(--series-2)' }]
  const f = figure(slot, {
    id: 'bn-monthly', title, legend: series.map((v) => ({ label: v.label, color: v.color })),
    sub: 'Cancellations include names carried over from the state registers in 2012. Most lapsed when not renewed, and ASIC cancels them in batches; few are business closures.',
  })
  f.draw((body, width) => lineChart(body, width, {
    title, x, series, height: 240, xFormat: (d) => month(iso(d)), announce: (t) => { f.status.textContent = t },
  }))
  f.data({
    columns: [{ key: 'month', label: 'Month' }, { key: 'registered', label: 'Registered', num: true, format: int },
      { key: 'cancelled', label: 'Cancelled', num: true, format: int }],
    rows: monthly.months.map((m, i) => ({ month: m, registered: monthly.bn_registrations[i], cancelled: monthly.bn_cancellations[i] })),
  })
}

function companiesCharts(co, week) {
  const slot = $('[data-slot="co"]')
  yearOnYear(slot, co, co.registrations, week, {
    id: 'co-weekly', title: 'New companies each week',
    sub: 'Including super-fund trustee companies, which surge every July.',
    extra: (j) => [{ value: int(co.super_trustee[j]), label: 'super-fund trustees this week' }],
  })
  const start = co.weeks.indexOf(co.deregistrations_from), end = co.weeks.indexOf(week.week.start)
  const x = co.weeks.slice(start, end + 1).map(utc)
  const reg = co.registrations.slice(start, end + 1), dereg = co.deregistrations.slice(start, end + 1)
  const title = 'Registered and deregistered each week'
  const series = [{ label: 'Registered', values: reg, color: 'var(--series-1)' },
    { label: 'Deregistered', values: dereg, color: 'var(--series-2)' }]
  const f = figure(slot, {
    id: 'co-dereg', title, legend: series.map((v) => ({ label: v.label, color: v.color })),
    sub: `Since ${date(co.deregistrations_from)}: ASIC's file keeps about a year of deregistered companies, and our archive grows from there.`,
  })
  f.draw((body, width) => lineChart(body, width, {
    title, x, series, height: 240, xFormat: weekOf, announce: (t) => { f.status.textContent = t },
    band: { from: utc(co.provisional_from), to: x[x.length - 1], label: 'Provisional' },
    extra: (i) => (dereg[i] == null ? [] : [{ value: plus(reg[i] - dereg[i]), label: 'net change' }]),
  }))
  f.data({
    columns: [{ key: 'week', label: 'Week starting' }, { key: 'registered', label: 'Registered', num: true, format: int },
      { key: 'deregistered', label: 'Deregistered', num: true, format: int }],
    rows: x.map((d, i) => ({ week: iso(d), registered: reg[i], deregistered: dereg[i] })),
  })
}

function movers(ind) {
  const r = ind.registers.bn, [a, b] = ind.windows.w13
  const all = change(r.total.w13, r.total.w13_prev)
  const ranked = r.categories.filter((c) => c.w13 >= MOVER_MIN && c.w13_prev >= MOVER_MIN)
    .map((c) => ({ ...c, change: change(c.w13, c.w13_prev) })).sort((p, q) => q.change - p.change)
  const pick = ranked.length > 12 ? [...ranked.slice(0, 6), ...ranked.slice(-6)] : ranked
  const rows = pick.map((c) => ({
    label: c.name, href: `industries.html?cat=${encodeURIComponent(c.id)}#detail`, change: c.change, display: signed(c.change, 0),
    tip: [{ value: int(c.w13), label: 'last 13 weeks' }, { value: int(c.w13_prev), label: 'a year earlier' }],
    now: c.w13, before: c.w13_prev,
  }))
  const title = 'Fastest rising and falling industries in new business names'
  const f = figure($('[data-slot="movers"]'), {
    id: 'movers', title,
    sub: `Names registered ${date(a)} to ${date(b)}, against the same 13 weeks a year earlier. All business names: ${signed(all)}. Industries with fewer than ${MOVER_MIN} names in either period are left out.`,
  })
  f.draw((body, width) => divergingBars(body, width, { title, rows }))
  f.data({
    columns: [{ key: 'label', label: 'Industry' }, { key: 'now', label: 'Last 13 weeks', num: true, format: int },
      { key: 'before', label: 'A year earlier', num: true, format: int },
      { key: 'change', label: 'Change', num: true, format: (v) => signed(v) }],
    rows,
  })
}

function words(r) {
  const [a, b] = r.window
  const legend = [{ label: 'A year earlier', color: 'var(--before)', kind: 'dot' },
    { label: 'Last 13 weeks', color: 'var(--after)', kind: 'dot' }]
  const slot = $('[data-slot="words"]')
  for (const [key, title] of [['rising', 'Rising'], ['falling', 'Falling']]) {
    const rows = r[key].slice(0, 10).map((w) => ({
      label: w.word, href: `names.html?word=${encodeURIComponent(w.word)}`,
      before: w.per_10k_year_ago, after: w.per_10k, display: `${one(w.per_10k_year_ago)} → ${one(w.per_10k)}`,
      tip: [{ value: int(w.names), label: 'names, last 13 weeks' }, { value: int(w.names_year_ago), label: 'names, a year earlier' }],
      names: w.names, names_year_ago: w.names_year_ago,
    }))
    const t = `${title} words in new business names`
    const f = figure(slot, {
      id: `words-${key}`, title: t, legend,
      sub: `Uses per 10,000 new names, ${date(a)} to ${date(b)}, against a year earlier. Words in at least ${r.min_names} names from at least ${r.min_holders} different holders, ranked so that small counts don't dominate.`,
    })
    f.draw((body, width) => dumbbells(body, width, { title: t, rows }))
    f.data({
      columns: [{ key: 'label', label: 'Word' }, { key: 'before', label: 'Per 10k, a year earlier', num: true, format: one },
        { key: 'after', label: 'Per 10k, last 13 weeks', num: true, format: one },
        { key: 'names_year_ago', label: 'Names, a year earlier', num: true, format: int },
        { key: 'names', label: 'Names, last 13 weeks', num: true, format: int }],
      rows,
    })
  }
}

function cite(week) {
  const w = week.week
  const url = `${SITE}week.html?w=${w.start}`
  const text = `AU Business Pulse (${w.end.slice(0, 4)}). New Australian businesses, week of ${weekRange(w.start, w.end)}. `
    + `Data: ASIC and the Australian Business Register, CC BY 3.0 AU. ${url}`
  const status = h('span', { class: 'viz-status', 'aria-live': 'polite' })
  fill($('[data-slot="cite"]'),
    h('div', { class: 'cite' }, h('p', null, text),
      h('button', { type: 'button', class: 'btn', onclick: () => copyText(text, status) }, 'Copy citation'), status),
    h('ul', { class: 'prose' },
      h('li', null, h('a', { href: `week.html?w=${w.start}` }, 'This week on the record'), ', frozen as first published'),
      h('li', null, h('a', { href: 'data/feed.xml' }, 'Weekly Atom feed'), ' for feed readers and newsroom tools'),
      h('li', null, h('a', { href: 'methods.html#downloads' }, 'Every series as CSV or JSON'), ', free to reuse with attribution')))
}

async function main() {
  await initPage()
  const [week, bn, co, monthly, ind, rising] = await Promise.all([api('week.json'), api('series/bn_weekly.json'),
    api('series/co_weekly.json'), api('series/monthly.json'), api('industries.json'), api('words_rising.json')])
  headline(week)
  tiles(week, bn, co)
  namesCharts(bn, monthly, week)
  companiesCharts(co, week)
  movers(ind)
  words(rising)
  cite(week)
}
main().then(scrollToHash).catch((e) => failed($('[data-tiles]'), e))
