// Data and methods: sources and their dates, accuracy, the ASIC reconciliation, downloads, citation.
import { divergingBars } from '../lib/charts.js'
import { figure } from '../lib/figure.js'
import { $, api, copyText, date, failed, fill, h, initPage, int, pct, REPO, scrollToHash, signed, SITE } from '../lib/page.js'

const DOWNLOADS = [
  ['api/v1/meta.json', 'Dates, sources, versions and the attribution text'],
  ['api/v1/week.json', 'The reporting week and its five headline figures'],
  ['api/v1/series/bn_weekly.json', 'Business names registered and cancelled each week since May 2012'],
  ['api/v1/series/co_weekly.json', 'Companies registered (and super-fund trustees) and deregistered each week'],
  ['api/v1/series/monthly.json', 'The same, by calendar month'],
  ['api/v1/series/abn_flows.json', 'New, reactivated and cancelled ABNs between weekly extracts'],
  ['api/v1/industries.json', 'Names per industry and division: 13 and 52 weeks, each year, each month'],
  ['api/v1/words/index.json', 'Every searchable word, with yearly and monthly totals; counts per word in words/A.json to words/Z.json'],
  ['api/v1/words_rising.json', 'Words rising and falling fastest, with likely ranges'],
  ['api/v1/cloud/index.json', 'Word cloud word lists; weekly counts per word, one file per register and year (cloud/bn-2012.json…) plus the last two years (cloud/bn-recent.json, cloud/co-recent.json)'],
  ['api/v1/themes.json', 'Followed themes (AI, padel, NDIS…) by year and month'],
  ['api/v1/places.json', 'States per 10,000 residents, and postcodes with at least 20 new names'],
  ['api/v1/starting.json', 'Holders of new names: type, age of ABN, GST; active ABNs by status month'],
  ['api/v1/classifier.json', 'Rules version, coverage and measured accuracy'],
  ['api/v1/health.json', 'Data dates, the ASIC reconciliation and history checks'],
  ['weeks/index.json', 'Every week on the record; each week frozen in weeks/<Monday>.json'],
  ['feed.xml', 'Atom feed, one entry per week'],
]
const CSVS = ['bn_weekly', 'co_weekly', 'monthly', 'abn_flows', 'industries_bn', 'industries_co', 'industries_bn_yearly', 'words_yearly',
  'places_states', 'places_postcodes']

function sources(meta) {
  const s = meta.sources
  const rows = [
    [s.bn.label, s.bn.url, `Records to ${date(s.bn.data_through)}`, int(s.bn.rows), 'Weekly, Thursdays'],
    [s.co.label, s.co.url, `Records to ${date(s.co.data_through)}`, int(s.co.rows), 'Weekly, Wednesdays'],
    [s.abr.label, s.abr.url, `Extract of ${date(s.abr.extract_date)}`, int(s.abr.records), 'Weekly, Wednesdays'],
  ]
  fill($('[data-slot="sources"]'), h('div', { class: 'table-wrap' }, h('table', { class: 'data-table' },
    h('caption', null, `As used in the update of ${date(meta.built_at.slice(0, 10))}. All three are published on data.gov.au under CC BY 3.0 AU.`),
    h('thead', null, h('tr', null, ['Register', 'Latest data', 'Records', 'Updated'].map((t, i) => h('th', { scope: 'col', class: i === 2 ? 'num' : null }, t)))),
    h('tbody', null, rows.map(([label, url, latest, size, cadence]) => h('tr', null,
      h('th', { scope: 'row' }, h('a', { href: url }, label)), h('td', null, latest), h('td', { class: 'num' }, size), h('td', null, cadence)))))))
  const el = $('[data-dereg-from]')
  if (el) fill(el, date(meta.series_start.co_deregistrations))
}

function accuracy(cls) {
  const g = cls.gold, cov = cls.coverage_last_52_weeks
  const row = (label, e) => (e ? h('tr', null, h('th', { scope: 'row' }, label),
    h('td', { class: 'num' }, int(e.category.predicted)),
    h('td', { class: 'num' }, `${pct(e.category.precision, 0)}`), h('td', { class: 'num' }, `${pct(e.category.precision_ci[0], 0)}–${pct(e.category.precision_ci[1], 0)}`),
    h('td', { class: 'num' }, pct(e.division.precision, 0)), h('td', { class: 'num' }, pct(e.classified_share, 0))) : null)
  fill($('[data-slot="accuracy"]'),
    h('div', { class: 'table-wrap' }, h('table', { class: 'data-table' },
      h('caption', null, `Rules version ${cls.rules_version}: ${int(cls.categories)} industries, ${int(cls.keywords)} keywords in use.`),
      h('thead', null, h('tr', null, ['Held-out names', 'Classified', 'Right industry', '95% range', 'Right division', 'Share classified']
        .map((t, i) => h('th', { scope: 'col', class: i ? 'num' : null }, t)))),
      h('tbody', null, row('Held by companies', g.company), row('Held by sole traders', g.sole_trader)))),
    h('p', { class: 'note' }, `Over the last 52 weeks the rules placed ${pct(cov.bn.share, 0)} of new business names and ${pct(cov.co.share, 0)} of new companies `
      + '(not counting trustee and other structural names) in an industry.'))
}

function reconciliation(health) {
  const rows = health.reconciliation.map((r) => ({
    label: `${r.measure === 'company_registrations' ? 'Companies' : 'Business names'}, ${r.period}`, change: r.difference,
    display: signed(r.difference, 1), asic: r.asic, ours: r.ours, measure: r.measure, period: r.period,
    tip: [{ value: int(r.asic), label: 'ASIC published' }, { value: int(r.ours), label: 'our count' }],
  }))
  const close = rows.filter((r) => Math.abs(r.change) <= 0.01).length
  fill($('[data-slot="reconciliation-intro"]'), h('p', null,
    `We compare our counts with the figures ASIC publishes itself: company registrations by month, and business-name registrations by financial year. `
    + `${close} of ${rows.length} periods agree within 1%. Small differences are expected, because ASIC counts at the time and the register keeps changing; `
    + 'any period further out is shown here rather than hidden.'))
  const title = 'Our counts against ASIC\'s published figures'
  const f = figure($('[data-slot="reconciliation"]'), {
    id: 'reconciliation-gaps', title, sub: 'Difference from ASIC\'s figure, per cent.',
    source: 'ASIC published statistics (© ASIC) and our counts from ASIC data (CC BY 3.0 AU), via AU Business Pulse',
  })
  f.draw((body, width) => divergingBars(body, width, { title, rows }))
  f.data({
    columns: [{ key: 'measure', label: 'Measure' }, { key: 'period', label: 'Period' }, { key: 'asic', label: 'ASIC', num: true, format: int },
      { key: 'ours', label: 'Ours', num: true, format: int }, { key: 'change', label: 'Difference', num: true, format: (v) => signed(v, 2) }],
    rows,
  })
  const b = health.backfill
  if (b) {
    $('[data-slot="reconciliation"]').append(h('p', { class: 'note' }, `History before our archive: ${int(b.rows)} registrations rebuilt from ${b.sources} archived files. `
      + `Where consecutive files overlap, at least ${pct(b.min_overlap, 1)} of registrations match.`))
  }
}

function downloads() {
  const link = (p) => h('a', { href: `data/${p}` }, h('code', null, p))
  fill($('[data-slot="downloads"]'), h('table', { class: 'data-table' },
    h('caption', null, `Base address: ${SITE}data/`),
    h('thead', null, h('tr', null, h('th', { scope: 'col' }, 'File'), h('th', { scope: 'col' }, 'What it holds'))),
    h('tbody', null,
      DOWNLOADS.map(([p, what]) => h('tr', null, h('td', null, link(p)), h('td', null, what))),
      h('tr', null, h('td', null, CSVS.map((c, i) => [i ? ', ' : '', link(`csv/${c}.csv`)])), h('td', null, 'The same series as CSV files, for spreadsheets')))))
}

function cite(meta) {
  const year = meta.built_at.slice(0, 4)
  const text = `AU Business Pulse (${year}). New Australian business names and companies, week by week. `
    + `Data: ASIC and the Australian Business Register, CC BY 3.0 AU. ${SITE}`
  const status = h('span', { class: 'viz-status', 'aria-live': 'polite' })
  fill($('[data-slot="cite"]'),
    h('div', { class: 'cite' }, h('p', null, text), h('button', { type: 'button', class: 'btn', onclick: () => copyText(text, status) }, 'Copy citation'), status),
    h('div', { class: 'prose' }, h('p', null, 'For a particular week, cite its page on the record, which never changes. Software can read ',
      h('a', { href: `${REPO}/blob/main/CITATION.cff` }, 'CITATION.cff'), ' in the repository.'),
    h('p', null, 'Found a wrong industry or a number that looks off? ', h('a', { href: `${REPO}/issues` }, 'Open an issue'),
      ' or suggest a change to the rules by pull request.')))
}

async function main() {
  const meta = await initPage()
  sources(meta)
  downloads()
  cite(meta)
  const [cls, health] = await Promise.all([api('classifier.json'), api('health.json')])
  accuracy(cls)
  reconciliation(health)
}
main().then(scrollToHash).catch((e) => failed($('[data-slot="sources"]'), e))
