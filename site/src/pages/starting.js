// Who's starting: who holds new business names, how new their ABN is, GST, trustee companies, ABNs.
import { lineChart, rankBars } from '../lib/charts.js'
import { figure } from '../lib/figure.js'
import { $, addDays, api, date, failed, fill, h, initPage, int, month, pct, scrollToHash, utc, weekRange } from '../lib/page.js'

const ENTITY = {
  individual: 'Individuals (sole traders)', company: 'Companies', trust: 'Trusts', partnership: 'Partnerships',
  super_fund: 'Super funds', government: 'Government bodies', other: 'Other entities', unmatched: 'Not matched to an ABN',
}
const AGE = {
  '0-30': 'Under a month old', '31-365': '1 to 12 months old', over_365: 'Over a year old',
  status_changed: 'ABN cancelled or restarted since', unknown: 'Not matched to an ABN',
}
const GST = { registered: 'Registered for GST', not_registered: 'Not registered', cancelled: 'GST registration cancelled', unmatched: 'Not matched to an ABN' }
const iso = (d) => d.toISOString().slice(0, 10)
const weekOf = (d) => `Week of ${weekRange(iso(d), addDays(iso(d), 6))}`

/** Ranked (or naturally ordered) shares of a count dictionary. */
function shares(slot, o) {
  const total = Object.values(o.counts).reduce((s, v) => s + v, 0)
  let rows = Object.entries(o.labels).filter(([k]) => k in o.counts).map(([k, label]) => ({
    key: k, label, names: o.counts[k], value: total ? o.counts[k] / total : 0, display: pct(total ? o.counts[k] / total : 0, 1),
    tip: [{ value: int(o.counts[k]), label: 'names' }],
  }))
  if (o.rank) rows = [...rows.filter((r) => r.key !== 'unmatched').sort((a, b) => b.value - a.value), ...rows.filter((r) => r.key === 'unmatched')]
  const f = figure(slot, { id: o.id, title: o.title, sub: o.sub })
  f.draw((body, width) => rankBars(body, width, { title: o.title, rows }))
  f.data({
    columns: [{ key: 'label', label: o.column }, { key: 'names', label: 'Names', num: true, format: int },
      { key: 'value', label: 'Share', num: true, format: (v) => pct(v, 1) }],
    rows,
  })
}

function holders(s) {
  const [a, b] = s.window, span = `${date(a)} to ${date(b)}`
  const grid = $('[data-slot="holders"]')
  shares(grid, { id: 'holders-entity', title: 'Who holds them', counts: s.bn_holders.entity, labels: ENTITY, rank: true, column: 'Holder',
    sub: `New business names, ${span}, by the type of ABN that holds them.` })
  shares(grid, { id: 'holders-age', title: 'How new the holder\'s ABN was', counts: s.bn_holders.abn_age_days, labels: AGE, column: 'Age of ABN',
    sub: 'Age of the holder\'s ABN when the name was registered. Under a month usually means a brand-new business. '
      + 'An ABN cancelled or restarted since then can\'t be dated, so it is counted apart.' })
  shares(grid, { id: 'holders-gst', title: 'GST registration of the holder', counts: s.bn_holders.gst_when_matched, labels: GST, column: 'GST',
    sub: 'When the name was first matched to its ABN. Businesses must register once turnover reaches $75,000 a year.' })

  const m = s.bn_holders_monthly, x = m.months.map(utc)
  const other = m.months.map((_, i) => Object.entries(m.entity).filter(([k]) => !['individual', 'company', 'unmatched'].includes(k))
    .reduce((t, [, v]) => t + (v[i] ?? 0), 0))
  const series = [{ label: 'Individuals', values: m.entity.individual, color: 'var(--series-1)' },
    { label: 'Companies', values: m.entity.company, color: 'var(--series-2)' },
    { label: 'Trusts, partnerships and others', values: other, color: 'var(--series-3)' }]
  const title = 'New business names each month, by holder'
  const f = figure($('[data-slot="holders-monthly"]'), {
    id: 'holders-monthly', title, legend: series.map((v) => ({ label: v.label, color: v.color })),
    sub: `The last ${m.months.length} complete months.`,
  })
  f.draw((body, width) => lineChart(body, width, { title, x, series, height: 260, xFormat: (d) => month(iso(d)),
    announce: (t) => { f.status.textContent = t } }))
  f.data({
    columns: [{ key: 'month', label: 'Month' }, ...series.map((v, i) => ({ key: `s${i}`, label: v.label, num: true, format: int }))],
    rows: m.months.map((mm, i) => Object.assign({ month: mm }, ...series.map((v, j) => ({ [`s${j}`]: v.values[i] })))),
  })
}

function trustees(co, week) {
  const end = co.weeks.indexOf(week.week.start)
  const x = co.weeks.slice(0, end + 1).map(utc), values = co.super_trustee.slice(0, end + 1)
  const title = 'New super-fund trustee companies each week'
  const f = figure($('[data-slot="trustees"]'), {
    id: 'trustees-weekly', title,
    sub: 'Companies registered to act as trustee of a self-managed super fund (ASIC subclass PSTC). They are counted in new companies, '
      + 'but kept out of the industry figures.',
  })
  f.draw((body, width) => lineChart(body, width, { title, x, height: 240, endValue: true, xFormat: weekOf,
    series: [{ label: 'Trustee companies', values, color: 'var(--series-1)' }],
    extra: (i) => [{ value: pct(co.registrations[i] ? values[i] / co.registrations[i] : null, 0), label: 'of all new companies' }],
    band: { from: utc(co.provisional_from), to: x[x.length - 1], label: 'Provisional' },
    announce: (t) => { f.status.textContent = t } }))
  f.data({
    columns: [{ key: 'week', label: 'Week starting' }, { key: 'n', label: 'Trustee companies', num: true, format: int },
      { key: 'all', label: 'All new companies', num: true, format: int }],
    rows: x.map((d, i) => ({ week: iso(d), n: values[i], all: co.registrations[i] })),
  })
}

function abns(flows, s) {
  const note = $('[data-slot="abn-flows"]')
  if (!flows.batches.length) {
    fill(note, h('strong', null, `Weekly ABN counts start after ${date(flows.next_flow_expected)}.`),
      ' New, reactivated and cancelled ABNs are counted by comparing each weekly ABN extract with the one before; the first comparison '
      + 'needs a second extract. ABNs cover contractors and gig workers as well as businesses.')
  } else {
    const last = flows.batches[flows.batches.length - 1]
    fill(note, h('strong', null, `${int(last.new + last.reactivated)} ABNs started or restarted`),
      ` between the extracts of ${date(last.prev_extract)} and ${date(last.extract)} (${int(last.new)} new, ${int(last.reactivated)} reactivated); `
      + `${int(last.cancelled)} were cancelled, mostly by the ABR for inactivity.`)
  }
  const a = s.active_abns_by_status_month, x = a.months.map(utc)
  const other = a.months.map((_, i) => Object.entries(a.entity).filter(([k]) => !['individual', 'company'].includes(k))
    .reduce((t, [, v]) => t + (v[i] ?? 0), 0))
  const series = [{ label: 'Individuals', values: a.entity.individual, color: 'var(--series-1)' },
    { label: 'Companies', values: a.entity.company, color: 'var(--series-2)' },
    { label: 'Trusts, partnerships and others', values: other, color: 'var(--series-3)' }]
  const title = 'Active ABNs by the month their current status began'
  const f = figure($('[data-slot="abns"]'), {
    id: 'abns-status', title, legend: series.map((v) => ({ label: v.label, color: v.color })),
    sub: `From the ABN extract of ${date(a.extract)}. Not a count of new ABNs: it includes reactivated and backdated ABNs, `
      + 'and earlier months shrink as ABNs are later cancelled.',
  })
  f.draw((body, width) => lineChart(body, width, { title, x, series, height: 260, xFormat: (d) => month(iso(d)),
    extra: (i) => [{ value: pct(a.entity.individual[i] ? a.gst_within_30_days.individual[i] / a.entity.individual[i] : null, 0), label: 'of individuals had GST within 30 days' }],
    announce: (t) => { f.status.textContent = t } }))
  f.data({
    columns: [{ key: 'month', label: 'Month status began' }, ...series.map((v, i) => ({ key: `s${i}`, label: v.label, num: true, format: int })),
      { key: 'gst_ind', label: 'Individuals with GST within 30 days', num: true, format: int },
      { key: 'gst_co', label: 'Companies with GST within 30 days', num: true, format: int }],
    rows: a.months.map((mm, i) => Object.assign({ month: mm, gst_ind: a.gst_within_30_days.individual[i], gst_co: a.gst_within_30_days.company[i] },
      ...series.map((v, j) => ({ [`s${j}`]: v.values[i] })))),
  })
}

async function main() {
  await initPage()
  const [s, co, week, flows] = await Promise.all([api('starting.json'), api('series/co_weekly.json'), api('week.json'), api('series/abn_flows.json')])
  holders(s)
  trustees(co, week)
  abns(flows, s)
}
main().then(scrollToHash).catch((e) => failed($('[data-slot="holders"]'), e))
