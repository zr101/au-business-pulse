# Attribution and licences

## Source data

AU Business Pulse is built from three public datasets published on data.gov.au under the
[Creative Commons Attribution 3.0 Australia licence](https://creativecommons.org/licenses/by/3.0/au/):

| Dataset | Publisher | Link |
|---|---|---|
| ASIC Business Names Dataset | Australian Securities and Investments Commission (ASIC) | https://data.gov.au/data/dataset/asic-business-names |
| ASIC Company Dataset | Australian Securities and Investments Commission (ASIC) | https://data.gov.au/data/dataset/asic-companies |
| ABN Bulk Extract | Australian Business Register (ABR) | https://data.gov.au/data/dataset/abn-bulk-extract |

**Changes we make:** we combine the three registers, compare weekly ABR extracts to derive new,
reactivated and cancelled ABNs, keep an archive of records that later age out of ASIC's files,
classify business and company names into industries with our own keyword rules, and publish
aggregate statistics. Industry labels, comparisons and every derived figure are ours, not the
publishers'.

**No endorsement:** ASIC, the ABR and the ABS do not endorse this project or its outputs.

## Other sources

| What | Source | Terms | How we use it |
|---|---|---|---|
| Business-name cancellations, 2010 to 2025 | Files of ASIC data published at [nickjevershed/asic_business_names_register](https://github.com/nickjevershed/asic_business_names_register): a file ASIC supplied to a journalist, and monthly copies of ASIC's own dataset | No licence stated | Kept only in the project's encrypted archive and used **only for aggregate counts**; never republished |
| State population | Australian Bureau of Statistics, [National, state and territory population](https://www.abs.gov.au/statistics/people/population/national-state-and-territory-population) (ERP), via the ABS Data API | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) | Names per 10,000 residents on the Places page ([`data/reference/state_population.csv`](data/reference/state_population.csv)) |
| Published registration counts | ASIC annual reports and company registration statistics, as cited row by row in [`data/reference/asic_published.csv`](data/reference/asic_published.csv) | © ASIC; **not covered by our CC BY licence** | Figures quoted only to check our counts against ASIC's (the reconciliation on the Data & methods page) |

## Our contributions

| Path | Licence |
|---|---|
| Code (`pulse/`, `site/`, `tests/`, workflows) | MIT — see [LICENSE](LICENSE) |
| Our data and rules (`data/`, `rules/`) | CC BY 4.0 for our contributions — see [DATA_LICENSE](DATA_LICENSE); upstream fields remain under CC BY 3.0 AU as above |
| Labelled names (`rules/gold/*.csv`) | The names are ASIC data (CC BY 3.0 AU); the labels are ours (CC BY 4.0). The labels were made by AI labellers: see [rules/gold/README.md](rules/gold/README.md) |
| `data/reference/asic_published.csv` | © ASIC (see above); excluded from our CC BY licence |
| `data/reference/state_population.csv` | ABS, CC BY 4.0 |
