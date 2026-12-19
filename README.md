# AU Business Pulse

The free, open, weekly record of what Australia is registering: new business names,
companies and ABNs, by industry, place and structure. Every number is reproducible from
public ASIC and Australian Business Register data, and every rule is open to correction.
**Trends, not leads.**

**Site:** <https://zr101.github.io/au-business-pulse/>

## What it shows

| Page | Answers |
|---|---|
| [This week](https://zr101.github.io/au-business-pulse/) | How many business names and companies were registered last week, against the same weeks a year earlier, and how that has moved since 2012 |
| [Industries](https://zr101.github.io/au-business-pulse/industries.html) | Which industries are growing or shrinking: 67 categories in the 19 ANZSIC divisions, over 13 and 52 weeks, each month and (for business names) each year since 2012 |
| [Name trends](https://zr101.github.io/au-business-pulse/names.html) | How often any word is used in new business names, each year since 2012 and each month: AI, padel, matcha, NDIS, vape… plus the words rising and falling fastest |
| [Word cloud](https://zr101.github.io/au-business-pulse/words.html) | The words used most in new business names or company names over the last month, 6 or 12 months, or any dates you choose, each coloured by whether it is more or less common than a year earlier |
| [Places](https://zr101.github.io/au-business-pulse/places.html) | New names per 10,000 residents by state, and the busiest postcodes |
| [Who's starting](https://zr101.github.io/au-business-pulse/starting.html) | Sole traders, companies and trusts; how new their ABNs are; GST take-up; super-fund trustee companies |
| [Data & methods](https://zr101.github.io/au-business-pulse/methods.html) | Sources, definitions, measured accuracy, a check against ASIC's own figures, downloads and how to cite |

Each week's figures are also frozen on the day they are first published
([`week.html`](https://zr101.github.io/au-business-pulse/week.html)), so revisions stay
visible, and announced in an [Atom feed](https://zr101.github.io/au-business-pulse/data/feed.xml).

## Data and API

Every chart reads plain JSON files that anyone can download or call, with CSV copies of the
main series. They hold counts only: no names of businesses or people, no ABNs, no addresses.
The [data dictionary](data/README.md) describes every file and field; start with
<https://zr101.github.io/au-business-pulse/data/api/v1/meta.json>.

## How it works

A scheduled GitHub Actions workflow ([`update.yml`](.github/workflows/update.yml)) checks
data.gov.au daily. When ASIC's Business Names or Companies files, or the ABR's weekly bulk
extract, change, it:

1. **Captures** them into the project's archive.
   - **ABN flows:** consecutive weekly ABR extracts are compared to count new, reactivated,
     cancelled and vanished ABNs, which a single snapshot cannot show.
   - **A memory longer than ASIC's:** ASIC's files keep cancelled names and deregistered
     companies for only about 12 months, so the archive keeps every record it has seen.
     Business-name history back to 2010 comes from earlier copies of ASIC's data.
   - The archive is encrypted and stored as a release asset;
     [`data/state.json`](data/state.json) records which one is current.
2. **Classifies** every name into an industry with open keyword rules
   ([`rules/industry_rules.yaml`](rules/industry_rules.yaml)). No AI model or paid service
   runs in the pipeline.
3. **Publishes** aggregate counts to [`data/`](data/), checks that no multi-word text in the
   output is a registered name and no number is a valid ABN, commits the result and redeploys
   the site.

Pushing a change to the code, rules or site republishes from the existing archive.

## How far to trust it

- **Industry labels come from keywords in names,** so many names (brand names, people's
  names) can't be classified: in the last year the rules placed roughly 2 in 5 new business
  names and 3 in 10 new companies. Of the names the rules do classify, about 91% of company-held
  names and 85% of sole traders' names are put in the right category, measured on held-out
  names. Those reference labels were made by AI labellers, not experts; see
  [`rules/gold/`](rules/gold/README.md). The live figures are on the
  [Data & methods](https://zr101.github.io/au-business-pulse/methods.html) page.
- **Industry counts are counts of names, not of businesses.** One holder registering
  three names counts three times.
- **Counts are checked against ASIC's published figures**, and every gap of more than 1% is
  shown on the Data & methods page, not hidden.
- **Registers are never added together:** one business can hold an ABN, a company and
  several business names.

Found a wrong industry or a number that looks off? [Open an issue](https://github.com/zr101/au-business-pulse/issues)
or suggest a rule change by pull request. Every rule change is measured against the held-out
company-held names, in CI and again before each publish, and is not published if their precision
falls below 85% or more than a point below the recorded baseline. The sole-trader sample is kept
private in the encrypted state; it is measured and reported with each publish, but does not gate.

## Privacy

The pipeline never reads the ABR's legal-name fields, so individuals' legal names never
enter it. Published files hold counts, and single words only once at least 20 names from at
least 10 different holders used them in a year, so one business filing a batch of names can't
make a word appear. Holders are distinct ABNs. ASIC no longer shows the ABN of a cancelled name,
so for those the names registered on one day count as one holder, and a business that filed on
ten or more different days could still count as several. A check in every build fails the publish if any multi-word text in the output
(other than our own category names, keywords and labels) equals a registered name, or any
number passes the ABN checksum. Logs, which are public, print counts only.

## Run it locally

```sh
uv sync
uv run pytest                    # synthetic fixtures; no network
uv run python -m pulse check     # what has changed upstream
```

Publishing needs the encrypted archive: `STATE_KEY` in the environment and the GitHub CLI
signed in. Then:

```sh
uv run python -m pulse publish   # rebuilds data/
cd site && npm ci && rm -rf public/data && cp -R ../data public/data && npm run dev
```

`PULSE_WORK` (default `~/.cache/au-business-pulse`) holds downloads and scratch databases,
outside the repository.

To run your own copy, fork the repository, add a `STATE_KEY` secret (`openssl rand -base64 32`),
create a release tagged `state`, set Pages to deploy from GitHub Actions, and run the update
workflow by hand with **bootstrap** ticked.

## Licences and attribution

Code is MIT. Our data and rules are CC BY 4.0. Source data © ASIC and the Australian
Business Register, used under CC BY 3.0 AU; population data from the ABS (CC BY 4.0).
ASIC's own published statistics, quoted for the reconciliation, are © ASIC and not covered
by our licence. See [ATTRIBUTION.md](ATTRIBUTION.md) and [CITATION.cff](CITATION.cff).
