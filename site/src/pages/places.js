// Places: new registrations per 10,000 residents by state and territory, and the busiest postcodes.
import { rankBars } from '../lib/charts.js'
import { figure } from '../lib/figure.js'
import { $, api, date, failed, fill, h, initPage, int, one, param, pct, scrollToHash, setParams } from '../lib/page.js'

const STATES = {
  NSW: 'New South Wales', VIC: 'Victoria', QLD: 'Queensland', WA: 'Western Australia', SA: 'South Australia',
  TAS: 'Tasmania', ACT: 'Australian Capital Territory', NT: 'Northern Territory',
}
const NOUN = { bn: 'business names', co: 'companies' }
const QUARTER = { Q1: 'March', Q2: 'June', Q3: 'September', Q4: 'December' }
const state = { register: param('register') === 'co' ? 'co' : 'bn' }
const TOP = 25

function controls(onChange) {
  const seg = $('[data-control="register"]')
  const sync = () => seg.querySelectorAll('button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.value === state.register)))
  seg.addEventListener('click', (e) => {
    const b = e.target.closest('button')
    if (!b || b.dataset.value === state.register) return
    state.register = b.dataset.value
    sync()
    onChange()
  })
  sync()
}

function renderStates(p, f) {
  const reg = state.register, [a, b] = p.window, noun = NOUN[reg]
  const [year, q] = p.population_period.split('-')
  const national = p.states.reduce((s, x) => s + x[reg], 0)
  const rows = p.states.map((s) => ({
    label: STATES[s.state] ?? s.state, value: s[`${reg}_per_10k`], display: one(s[`${reg}_per_10k`]), names: s[reg],
    population: s.population, share: national ? s[reg] / national : null,
    tip: [{ value: int(s[reg]), label: `new ${noun}` }, { value: int(s.population), label: 'residents' },
      { value: pct(national ? s[reg] / national : null, 1), label: 'of the national total' }],
  })).sort((x, y) => y.value - x.value)
  const title = `New ${noun} per 10,000 residents`
  const cov = p.coverage[reg]
  f.title(title).sub(`${date(a)} to ${date(b)}, by the state of the holder's ABN. Residents: ABS estimated resident population, `
    + `${QUARTER[q] ?? q} quarter ${year}.`)
  f.note(reg === 'bn'
    ? `${int(cov.with_state)} of ${int(cov.total)} new business names (${pct(cov.with_state / cov.total, 1)}) could be placed in a state through the holder's ABN.`
    : `${int(cov.with_state)} of ${int(cov.total)} new companies (${pct(cov.with_state / cov.total, 0)}), not counting super-fund trustee companies, `
      + 'could be placed through an ABN: many new companies have none yet. Companies also often use an adviser\'s address.')
  f.draw((body, width) => rankBars(body, width, { title, rows }))
  f.data({
    columns: [{ key: 'label', label: 'State or territory' }, { key: 'names', label: `New ${noun}`, num: true, format: int },
      { key: 'population', label: 'Residents', num: true, format: int }, { key: 'value', label: 'Per 10,000 residents', num: true, format: one },
      { key: 'share', label: 'Share of national total', num: true, format: (v) => pct(v, 1) }],
    rows,
  })
}

function renderPostcodes(p, f) {
  const coNote = $('[data-slot="postcodes"] .co-note')
  f.root.hidden = state.register === 'co'
  coNote.hidden = state.register !== 'co'
  const rows = p.postcodes.slice(0, TOP).map((x) => ({
    label: `${x.postcode} ${x.state}`, value: x.bn, display: int(x.bn), postcode: x.postcode, state: x.state,
    tip: [{ value: int(x.bn), label: 'new business names' }],
  }))
  const title = `The ${TOP} postcodes with the most new business names`
  f.title(title).sub(`${date(p.window[0])} to ${date(p.window[1])}, by the postcode of the holder's ABN.`)
  f.draw((body, width) => rankBars(body, width, { title, rows }))
  f.data({
    columns: [{ key: 'postcode', label: 'Postcode' }, { key: 'state', label: 'State' }, { key: 'value', label: 'New business names', num: true, format: int }],
    rows: p.postcodes.map((x) => ({ postcode: x.postcode, state: x.state, value: x.bn })),
  })
}

function lookup(p) {
  const out = $('[data-postcode-result]'), input = $('#postcode')
  const rank = new Map(p.postcodes.map((x, i) => [x.postcode, i + 1]))
  $('[data-postcode]').addEventListener('submit', (e) => {
    e.preventDefault()
    const pc = input.value.trim()
    if (!/^\d{4}$/.test(pc)) { fill(out, 'Enter a four-digit postcode.'); return }
    const i = rank.get(pc)
    if (!i) {
      fill(out, `Postcode ${pc} had fewer than ${p.min_postcode_names} new business names in the last 52 weeks, or none we could place.`)
      return
    }
    const x = p.postcodes[i - 1]
    fill(out, h('strong', null, `Postcode ${pc} (${x.state}): ${int(x.bn)} new business names`),
      ` in the last 52 weeks, number ${int(i)} of the ${int(p.postcodes.length)} postcodes with at least ${p.min_postcode_names}.`)
  })
}

async function main() {
  await initPage()
  const p = await api('places.json')
  const statesFig = figure($('[data-slot="states"]'), {
    id: 'states-rate', title: '', source: 'ASIC and ABR data (CC BY 3.0 AU) and ABS population (CC BY 4.0), via AU Business Pulse',
  })
  const slot = $('[data-slot="postcodes"]')
  slot.append(h('p', { class: 'callout co-note', hidden: true }, 'Postcode counts are for business names only: companies often register at an ',
    'accountant\'s or adviser\'s address, which piles them into a few city postcodes.'))
  const pcFig = figure(slot, { id: 'postcodes-top', title: '' })
  const render = () => {
    setParams({ register: state.register === 'bn' ? null : state.register })
    renderStates(p, statesFig)
    renderPostcodes(p, pcFig)
  }
  controls(render)
  lookup(p)
  render()
}
main().then(scrollToHash).catch((e) => failed($('[data-slot="states"]'), e))
