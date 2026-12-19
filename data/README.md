# Data dictionary

Everything the site shows comes from the files described here. They are rebuilt by the
[update workflow](../.github/workflows/update.yml) whenever ASIC or the ABR publish new data
(usually twice a week), and served at:

```
https://zr101.github.io/au-business-pulse/data/<path>
```

for example <https://zr101.github.io/au-business-pulse/data/api/v1/meta.json>. GitHub Pages
serves them to any origin, so a browser app can read them directly. Please cache: they change
at most a few times a week.

They contain **counts only**: no business names, no ABNs, no addresses. A single word appears
in the name-trend files only if, in some year, at least 20 new business names from at least 10
different holders used it, or if it is on the rising or falling list (which needs 30 names
from 15 holders). Holders are distinct ABNs; where ASIC no longer shows a cancelled name's ABN,
the names registered on one day count as one holder, so a business that filed on many different
days can count as several. A word from company names appears in the word-cloud files only if,
in some year, at least 20 new company names used it, from companies in at least 10 different
postcodes (as recorded in the ABN register), so one adviser registering a batch of companies
can't make a word appear.

## Conventions

- **Three registers, never added together.** `bn` is ASIC's Business Names register, `co` is
  ASIC's Companies register and `abr` is the Australian Business Register (ABNs). One business
  can appear in all three.
- **Weeks run Monday to Sunday** and are keyed by the Monday, as an ISO date (`2026-12-07`).
  Months are `YYYY-MM`. Date ranges are `[first, last]` pairs, both inclusive.
- **"A year earlier" is the same days 364 days back**, so a week is always compared with
  the same weekdays.
- **The reporting week** is the latest full week covered by both ASIC files. Weeks from
  `provisional_from` on can still grow a little as late records arrive.
- **`null` means not measured** (for example, company deregistrations before our archive
  covers them), never zero.
- **Every JSON file under `api/v1/` except `meta.json` has a `meta` block:** `schema_version`,
  `dataset`, `reporting_week`, `rules_version` (the industry rules that produced it),
  `attribution`, `licence` and `source`. `meta.json` and the files in `weeks/` carry
  `schema_version` and `attribution` at the top level. Every CSV has a `source` column.
- **Stability.** Fields may be added within `api/v1`. Removing a field or changing its meaning
  raises `schema_version` and moves the files to a new path (`api/v2`).

## Files

### `api/v1/meta.json`

When and from what the files were built.

| Field | Meaning |
|---|---|
| `built_at` | Time of the build (UTC) |
| `reporting_week` | `start`, `end` and `provisional_from` of the reporting week |
| `sources.bn`, `sources.co` | `label`, `url`, `file_date` (the date in ASIC's file name), `data_through` (the last full day in the file) and `rows` |
| `sources.abr` | `label`, `url`, `extract_date` and `records` of the latest ABN Bulk Extract |
| `series_start` | First complete week of each series: `bn` (2012-05-28, when the national register began), `co_registrations` and `co_deregistrations` |
| `captured` | What the pipeline last captured from each source, with upstream modification times |
| `code_version`, `rules_version` | Hashes of the code and of the industry rules |

### `api/v1/week.json`

The reporting week (`week.start`, `week.end`, `week.holiday`), the comparison windows
(`compare.current` and `compare.year_ago`: the last four weeks and the same four weeks a year
earlier) and five `tiles`:

| `id` | Counts |
|---|---|
| `bn_registrations` | New business names |
| `co_registrations` | New companies; `super_trustee` gives how many of them are super-fund trustee companies (ASIC subclass PSTC) |
| `abn_new` | New and reactivated ABNs between consecutive weekly extracts (`new`, `reactivated`, `extract`, `span_days`). `status` is `pending`, with `first_flow_expected`, until two extracts have been compared |
| `bn_cancellations` | Business names cancelled or lapsed: mostly names not renewed, not business closures |
| `co_deregistrations` | Companies deregistered; `comparison_from` is when a year-on-year comparison becomes possible |

Each tile has `week` (the reporting week's count), `four_weeks`, `four_weeks_year_ago`,
`change` (the ratio minus one, or `null`) and `note`. The `abn_new` tile differs: while
`pending` it has only `id`, `status`, `week` (`null`), `note` and `first_flow_expected`; after
that it has `change`, and `four_weeks` and `four_weeks_year_ago` once a year of weekly
comparisons exists.

### `api/v1/series/bn_weekly.json` · `co_weekly.json` · `monthly.json`

Parallel arrays: `weeks` (or `months`) and one array per measure, of the same length.

- `bn_weekly`: `registrations` and `cancellations` each week since 28 May 2012. History
  from before our archive began comes from earlier copies of ASIC's data (see
  [ATTRIBUTION.md](../ATTRIBUTION.md)).
- `co_weekly`: `registrations` (including super-fund trustees), `super_trustee` and
  `deregistrations` (from `deregistrations_from`; `null` before). ASIC's file keeps
  deregistered companies for only about a year, so the company series start later.
- `monthly`: `bn_registrations`, `bn_cancellations`, `co_registrations`, `co_super_trustee`
  and `co_deregistrations` by calendar month.

### `api/v1/series/abn_flows.json`

One entry in `batches` per comparison of consecutive weekly ABR extracts:
`prev_extract`, `extract`, `span_days` (7 for a normal week), and counts of `new`,
`reactivated`, `cancelled`, `new_cancelled` (first seen already cancelled), `vanished` (no
longer in the extract), `reappeared`, `gst_registered` and `gst_cancelled`. `new_by_entity`
splits new and reactivated ABNs by holder type. Also `first_extract`, `latest_extract` and
`next_flow_expected`.

### `api/v1/industries.json`

Names classified into industries by our [keyword rules](../rules/industry_rules.yaml).
`windows` gives the date ranges `w13` (last 13 weeks), `w52` (last 52 weeks) and the same
windows a year earlier (`w13_prev`, `w52_prev`). `min_keyword_names` and `min_keyword_holders`
are the floors for listing a keyword in `top_keywords` (the holder floor applies to business
names only). For each register in `registers.bn` and `registers.co`:

| Field | Meaning |
|---|---|
| `total`, `classified`, `unclassified` | Counts per window |
| `structural` | Names that describe a structure, not an industry (trustee companies; for companies also super-fund trustees, home-unit companies and names that are just an ACN), kept out of the industry shares |
| `categories` | One row per category: `id`, `name`, `division` (ANZSIC division letter), counts per window, and `top_keywords` (`[keyword, names]` pairs over the last 52 weeks, for keywords used by at least 20 names; for business names, from at least 10 holders) |
| `divisions` | The same counts per ANZSIC division (`id`, `name`) |
| `yearly` | Business names only: `years`, `total`, `unclassified` and `categories` (`id` → counts per year). `partial` marks years not fully covered |
| `monthly` | `months`, `total` and `categories` (`id` → counts per month; `_none` = unclassified) |

Counts are **names**, not businesses: a holder registering three bakery names counts three
times. Accuracy and coverage are in `classifier.json`.

### `api/v1/classifier.json`

The rules' `rules_version`, number of `categories` and `keywords`, whether generic words may
decide an industry (`weak_industry_words`), the share of names classified in the last 52
weeks (`coverage_last_52_weeks`), and `gold`: accuracy measured on held-out labelled names,
for company-held names (`company`) and sole traders (`sole_trader`). For each, `category` and
`division` give `precision` with a 95% Wilson interval (`precision_ci`), `predicted` (how many
labelled names the rules classified), `coverage` and `labelled`.

### `api/v1/words/index.json` and `api/v1/words/<letter>.json`

Single words in business names, for the Name trends page. `index.json` lists every searchable
word in `words` (used in some year by at least `min_names_in_a_year` names from at least
`min_holders_in_a_year` holders, plus every word on the rising and falling lists), the `years`
and `months` covered, and the number of new names in each (`year_totals`, `month_totals`), so
counts can be turned into rates. `partial` marks years not fully covered.

Counts per word are in one file per first letter (`A.json` … `Z.json`, `0.json` for digits),
listed in `shards`: `{"WORD": {"y": [...], "m": [...]}}`, aligned with `years` and `months`.
A name counts once per word however often the word appears in it.

### `api/v1/words_rising.json`

Words used more (`rising`) or less (`falling`) often in the last 13 weeks (`window`) than in
the same weeks a year earlier (`year_ago`). Per word: `names` and `holders` in each period,
`per_10k` rates, and `ratio_low`–`ratio_high`, a 95% range for the change in rate. Ranked by
the near end of that range. `min_names` and `min_holders` are the thresholds for inclusion;
the holder rule keeps one filer's batch of names from making a trend.

### `api/v1/cloud/index.json`, `api/v1/cloud/<register>-<year>.json` and `api/v1/cloud/<register>-recent.json`

Words used each week in new business names (`bn`) and company names (`co`), for the Word cloud
page. For each register, `index.json` gives `from` and `to` (the first Monday and last Sunday
covered), the `years` that have a file, `recent_from` (the first week of the recent file) and
`words`, ordered by use over the whole series. Business-name words are the words searchable on
Name trends; a company-name word is listed once, in some year, at least `min_names_in_a_year`
company names used it from at least `min_postcodes_in_a_year` postcodes. A short list of
common words (AND, THE, PTY, LTD, TRUST and others) is left out. Weeks from
`provisional_from` may still change.

`dispersion` is how much more the weekly share of a common word varies than chance alone would
make it (1 means not at all): the median, over the 100 most used words of the recent file's
settled weeks, of the average squared difference between consecutive weeks' shares, scaled so
independent names give 1. The page multiplies the variance of each change in share by it.

Each count file has `weeks` (Mondays), `words` (its columns), `total` (names or companies
registered that week, as in the weekly series) and `counts`: one row per week, aligned with the
file's `words`, giving how many new names used each word. A name counts once per word, and
trailing zeros are left off a row. A file's `words` follow the index's order as of the same
publish; match columns by word, not by position, because the order changes every week.
`<register>-<year>.json` holds the weeks whose Monday falls in that year;
`<register>-recent.json` holds the last `recent_weeks` weeks (fewer for companies, whose series
is shorter). Add up any run of weeks to get a period's counts.

### `api/v1/themes.json`

Followed themes (AI, padel, NDIS and others): for each, `id`, `label`, the `words` it
counts, and `yearly` and `monthly` counts of names using any of them, with `year_totals` and
`month_totals` for rates.

### `api/v1/places.json`

New names over the last 52 weeks (`window`) by state and postcode, from the address the
holder's ABN records. `states`: `state`, `population` (ABS, quarter in `population_period`),
`bn`, `bn_per_10k`, `co`, `co_per_10k`. `coverage` gives how many names could be placed.
`postcodes`: business names only, for postcodes with at least `min_postcode_names` names.
Company addresses are often an accountant's office, so company counts by place are rough.

### `api/v1/starting.json`

Who holds the business names registered in the last 52 weeks (`window`): `bn_holders.entity`
(individual, company, trust, partnership, super fund, government, other, unmatched),
`abn_age_days` (how old the holder's ABN was when the name was registered; `status_changed`
counts ABNs cancelled or restarted since, which can't be dated) and
`gst_when_matched`. `bn_holders_monthly` gives the entity split by month.
`active_abns_by_status_month` counts ABNs **still active** in the latest extract by the month
their current status began, with `gst_within_30_days`. That is not a count of new ABNs: ABNs
cancelled since are missing, and reactivations count as new.

### `api/v1/health.json`

`data_through` per source, build `notes`, how many recent business names could be matched to
an ABN with a location, checks on the historical files (`backfill`), and `reconciliation`:
our counts beside figures ASIC publishes (`measure`, `period`, `asic`, `ours`, `difference`).

### `weeks/index.json` and `weeks/<Monday>.json`

The record. The first time a week becomes the reporting week, its figures are written to
`weeks/<Monday>.json` and never changed afterwards, so later revisions stay visible: `week`,
`compare`, `tiles` as first published, `rising_words`, `industry_movers`, `published_at`,
`code_version` and `rules_version`. `index.json` lists every recorded week.

### `feed.xml`

An Atom feed with one entry per recorded week (the latest 26).

### `csv/`

The main series as CSV, for spreadsheets: `bn_weekly`, `co_weekly`, `monthly`, `abn_flows`,
`industries_bn`, `industries_co`, `industries_bn_yearly`, `words_yearly`, `places_states` and
`places_postcodes`. Columns match the JSON fields above; `provisional` flags weeks that may
still change.

## Files kept in git

The repository keeps the files above except `api/v1/words/`, `api/v1/cloud/`, `csv/` and `feed.xml`, which are
rebuilt every run and published only on the site, so `git log data/` is a history of every
published figure. It also keeps the pipeline's own records:

- `sources.json`: what was captured from each upstream file, and when.
- `state.json`: which encrypted archive (a release asset) holds the pipeline's state.
- `backfill.json`: row counts and overlap checks for the historical business-name files.
- `reference/`: ASIC's published counts used for reconciliation (© ASIC, not under our
  licence) and ABS state population (CC BY 4.0).

## Licence

Our data is CC BY 4.0; the upstream data is CC BY 3.0 AU (ASIC, ABR). Attribute as given in
the `attribution` field, or see [ATTRIBUTION.md](../ATTRIBUTION.md).
