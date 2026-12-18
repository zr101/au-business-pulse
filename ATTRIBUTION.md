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

**No endorsement:** ASIC and the ABR do not endorse this project or its outputs.

## Our contributions

| Path | Licence |
|---|---|
| Code (`pulse/`, `site/`, `tests/`, workflows) | MIT — see [LICENSE](LICENSE) |
| Our data and rules (`data/`, `rules/`) | CC BY 4.0 for our contributions — see [DATA_LICENSE](DATA_LICENSE); upstream fields remain under CC BY 3.0 AU as above |
