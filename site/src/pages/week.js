// A week on the record: the frozen first-published figures next to today's values.
import { $, api, change, date, failed, fill, h, initPage, int, load, param, signed, weekRange } from '../lib/page.js'

const MEASURES = [
  ['bn_registrations', 'New business names', (s) => s.bn.registrations],
  ['co_registrations', 'New companies', (s) => s.co.registrations],
  ['bn_cancellations', 'Business names cancelled', (s) => s.bn.cancellations],
  ['co_deregistrations', 'Companies deregistered', (s) => s.co.deregistrations],
]

const th = (text, cls) => h('th', { scope: 'col', class: cls }, text)

async function main() {
  await initPage()
  const index = await load('data/weeks/index.json')
  if (!index.weeks.length) {
    fill($('[data-slot="record"]'), h('p', { class: 'empty' }, 'No week is on the record yet.'))
    return
  }
  const wanted = param('w')
  const entry = index.weeks.find((x) => x.start === wanted) ?? index.weeks[0]
  const [rec, bn, co, ind] = await Promise.all([load(`data/weeks/${entry.start}.json`), api('series/bn_weekly.json'),
    api('series/co_weekly.json'), api('industries.json')])
  const w = rec.week
  document.title = `Week of ${weekRange(w.start, w.end)} · AU Business Pulse`
  fill($('[data-headline]'), `Week of ${weekRange(w.start, w.end)}`)
  fill($('[data-kicker]'), `On the record · first published ${date(rec.published_at.slice(0, 10))}`)
  if (wanted && wanted !== entry.start) {
    $('[data-slot="record"]').before(h('p', { class: 'callout' }, `No week starting ${wanted} is on the record; showing the latest.`))
  }

  const series = { bn, co }
  const tiles = Object.fromEntries(rec.tiles.map((t) => [t.id, t]))
  const rows = MEASURES.map(([id, label, pick]) => {
    const s = id.startsWith('bn') ? bn : co
    const i = s.weeks.indexOf(w.start)
    const now = i >= 0 ? pick(series)[i] : null
    const then = tiles[id]?.week ?? null
    return { label, then, now, diff: then != null && now != null ? now - then : null }
  })
  fill($('[data-slot="record"]'), h('div', { class: 'table-wrap' }, h('table', { class: 'data-table' },
    h('caption', null, `Week of ${weekRange(w.start, w.end)}: values as first published on ${date(rec.published_at.slice(0, 10))}, and today.`),
    h('thead', null, h('tr', null, th('Measure'), th('First published', 'num'), th('Today', 'num'), th('Revised by', 'num'))),
    h('tbody', null, rows.map((r) => h('tr', null, h('th', { scope: 'row' }, r.label),
      h('td', { class: 'num' }, int(r.then)), h('td', { class: 'num' }, int(r.now)),
      h('td', { class: 'num' }, r.diff == null ? '—' : r.diff === 0 ? 'unchanged' : `${r.diff > 0 ? '+' : '\u2212'}${int(Math.abs(r.diff))}`)))))),
  h('p', { class: 'note' }, `Rules version ${rec.rules_version}, code version ${rec.code_version}. `,
    'Weeks are revised when names are registered or cancelled with an earlier date, or when ASIC corrects its files.'))

  const names = Object.fromEntries(ind.registers.bn.categories.map((c) => [c.id, c.name]))
  fill($('[data-slot="then"]'),
    h('div', null, h('h3', { class: 'viz-title' }, 'Rising words'),
      h('p', { class: 'viz-sub' }, 'The ten words rising fastest in new business names at the time.'),
      h('ol', { class: 'prose' }, rec.rising_words.map((x) => h('li', null, h('a', { href: `names.html?word=${encodeURIComponent(x)}` }, x))))),
    h('div', null, h('h3', { class: 'viz-title' }, 'Industries moving most'),
      h('p', { class: 'viz-sub' }, 'Business names in the last 13 weeks against a year earlier, as published.'),
      h('ul', { class: 'prose' }, rec.industry_movers.map((m) => h('li', null, `${names[m.id] ?? m.id}: `,
        h('strong', null, signed(change(m.w13, m.w13_prev), 0)), ` (${int(m.w13_prev)} → ${int(m.w13)})`)))))

  fill($('[data-slot="weeks"]'), h('ul', { class: 'prose' }, index.weeks.map((x) => h('li', null,
    x.start === entry.start ? h('strong', null, `Week of ${weekRange(x.start, x.end)}`) : h('a', { href: `?w=${x.start}` }, `Week of ${weekRange(x.start, x.end)}`),
    ` · published ${date(x.published_at.slice(0, 10))}`))))
}
main().catch((e) => failed($('[data-slot="record"]'), e))
