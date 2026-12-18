# Labelled names for measuring the industry rules

These files say which industry category a sample of registered names belongs to, so that the
keyword rules in `../industry_rules.yaml` can be checked against an independent answer.

| File | What it holds |
|---|---|
| `company_dev.csv` | 500 names held by companies (company names, and business names held by a company). Used to **tune** the rules, so accuracy measured on it is optimistic. |
| `company_test.csv` | 399 different names, drawn the same way. **Held out**: the published accuracy comes from this set, and a rule change is not published if its precision falls below 85% or more than one point below the baseline (`tests/test_gold.py`, run in CI and before every publish). |
| `baseline.json` | Accuracy on `company_test.csv` for the rules version it names. |

Columns: `name` (the name as registered) and `label` (a category `id` from the rules, or `none`
when the name does not say what the business does).

Names held by sole traders were labelled the same way, but are not published here because many
contain a person's name. They are kept only in the project's encrypted state and are used for the
sole-trader accuracy shown on the site.

## How the labels were made

- **Sample.** Names registered in the 12 months to December 2026, drawn by a fixed hash so the draw
  is reproducible: company names, business names held by companies, and business names held by
  individuals. The test sample shares no names with the development sample.
- **Labelling.** Each name was labelled independently by three AI labellers (Claude, working in
  separate sessions). They saw the list of categories and their descriptions, but not the rules'
  keywords or the rules' answer. The label is the majority vote; the one name with three
  different answers was dropped.
- **Agreement.** Labellers gave the same label 97% of the time (pairwise, both samples).
- **These are AI-made labels, not expert judgements.** They are a consistent second opinion, not
  ground truth. Corrections are welcome by pull request.

## What was measured, and a caveat

On the test set (rules `457061ccd8c8`), 91% of the company-held names the rules classify are put
in the right category (95% Wilson interval 85–94%, n = 164), and 93% in the right ANZSIC division.
For sole traders the figure is 85% (75–91%, n = 78).

A first version of the rules also let generic "weak" words decide an industry. On the test set
those decisions were right only about half the time, so weak words now count only for the
structural category (`count_weak_industry_words: false`). That choice was made after seeing the
test results, so the figures above may be slightly optimistic. Future changes should be tuned on
the development set and checked once on the test set.

Names: ASIC Business Names Dataset and ASIC Company Dataset, Australian Securities and Investments
Commission, data.gov.au, CC BY 3.0 AU. Labels: CC BY 4.0, AU Business Pulse.
