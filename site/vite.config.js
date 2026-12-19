// Static multi-page site. Every page reads the precomputed JSON under data/, which the publish
// step writes and the workflow copies into public/data/ before building.
import { readFileSync } from 'node:fs'
import { basename, resolve } from 'node:path'
import { defineConfig } from 'vite'

const root = import.meta.dirname
const NAV = [
  ['index', 'This week'],
  ['industries', 'Industries'],
  ['names', 'Name trends'],
  ['words', 'Word cloud'],
  ['places', 'Places'],
  ['starting', "Who's starting"],
  ['methods', 'Data & methods'],
]
const PAGES = [...NAV.map(([p]) => p), 'week']
const REPO = 'https://github.com/zr101/au-business-pulse'

const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c])

function attribution() {
  const path = resolve(root, 'public/data/api/v1/meta.json')
  try {
    return JSON.parse(readFileSync(path, 'utf8')).attribution
  } catch {
    throw new Error(`${path} is missing: copy the published data into site/public/data before building (see README)`)
  }
}

const head = `
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="light dark">
  <link rel="icon" href="/favicon.svg" type="image/svg+xml">
  <link rel="alternate" type="application/atom+xml" title="AU Business Pulse, week by week" href="data/feed.xml">
  <script>try{var t=localStorage.getItem('theme');if(t==='light'||t==='dark')document.documentElement.dataset.theme=t}catch(e){}</script>`

const header = (page) => `
  <a class="skip" href="#main">Skip to content</a>
  <header class="masthead">
    <div class="masthead-top">
      <a class="brand" href="./" aria-label="AU Business Pulse, home">
        <span class="brand-name">AU Business Pulse</span>
        <svg class="brand-pulse" data-pulse viewBox="0 0 120 28" aria-hidden="true" focusable="false"></svg>
      </a>
      <p class="brand-tag">What Australia is registering, week by week. Open data, updated automatically.</p>
      <button class="theme-toggle" type="button" data-theme-toggle>Theme: auto</button>
    </div>
    <nav class="nav" aria-label="Main">
      <ul>${NAV.map(([p, label]) =>
        `<li><a href="${p === 'index' ? './' : `${p}.html`}"${p === page ? ' aria-current="page"' : ''}>${esc(label)}</a></li>`).join('')}</ul>
    </nav>
    <div class="dateline" data-dateline aria-live="polite"></div>
  </header>`

const footer = (text) => `
  <footer class="colophon">
    <div class="colophon-grid">
      <section>
        <h2>About</h2>
        <p>AU Business Pulse counts what Australians register each week, from the public ASIC and ABR registers.
          It publishes counts and trends, never contact details. Everything here is reproducible from the
          <a href="${REPO}">open code and data on GitHub</a>.</p>
        <p><a href="methods.html#downloads">Downloads and API</a> · <a href="data/feed.xml">Weekly Atom feed</a> ·
          <a href="methods.html#cite">How to cite</a> · <a href="${REPO}/issues">Report a problem</a></p>
        <p class="fineprint">Code: MIT. Our data and rules: CC BY 4.0. Upstream data keeps its own licences (see Data &amp; methods).</p>
      </section>
      <section>
        <h2>Attribution</h2>
        <p class="fineprint">${esc(text)}</p>
      </section>
    </div>
  </footer>`

function layout() {
  let text
  return {
    name: 'pulse-layout',
    transformIndexHtml: {
      order: 'pre',
      handler(html, ctx) {
        text ??= attribution()
        const page = basename(ctx.filename, '.html')
        return html.replace('<!--head-->', head).replace('<!--header-->', header(page)).replace('<!--footer-->', footer(text))
      },
    },
  }
}

export default defineConfig({
  base: '/au-business-pulse/',
  build: {
    rolldownOptions: { input: Object.fromEntries(PAGES.map((p) => [p, resolve(root, `${p}.html`)])) },
  },
  plugins: [layout()],
})
