# AU Business Pulse

The free, open, weekly record of what Australia is registering: new business names,
companies and ABNs, by industry, place and structure. Every number is reproducible from
public ASIC and Australian Business Register data, and every rule is open to correction.
**Trends, not leads.**

> Status: the weekly capture pipeline is live; the public site and its data downloads are
> being built. This page will describe them once they ship.

## How it works

A scheduled GitHub Actions workflow ([`update.yml`](.github/workflows/update.yml)) checks
data.gov.au daily. When ASIC's Business Names or Companies files, or the ABR's weekly bulk
extract, change, it captures them into the project's archive:

- **ABN flows:** consecutive weekly ABR extracts are compared to count new, reactivated,
  cancelled and vanished ABNs, which a single snapshot cannot show.
- **A memory longer than ASIC's:** ASIC's files keep cancelled names and deregistered
  companies for only about 12 months, so the archive keeps every record it has seen.
- **Privacy by construction:** the ABR parser never reads name elements, so individuals'
  legal names never enter the pipeline. The archive is encrypted and stored as a release
  asset; [`data/state.json`](data/state.json) records which one is current.

## Run it locally

```sh
uv sync
uv run pytest
uv run python -m pulse check
```

`PULSE_WORK` (default `~/.cache/au-business-pulse`) holds downloads and scratch databases,
outside the repository.

## Licences and attribution

Code is MIT. Our data and rules are CC BY 4.0. Source data © ASIC and the Australian
Business Register, used under CC BY 3.0 AU. See [ATTRIBUTION.md](ATTRIBUTION.md).
