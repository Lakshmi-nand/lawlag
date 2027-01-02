# Rule-change packs

A pack is one JSON file that describes how an old law maps to a new one. It lets LawLag load another
law change without new code. `income_tax_2025_demo.json` is a **demo** with three rules. It is not a
complete table and is not used in LawLag's results.

## Format

Each entry in `rules` has:

| Field | Meaning |
|---|---|
| `old_rule` | `section` (text) and `title`. `null` when the status is `NEW` |
| `new_rule` | `section` (text) and `title`. `null` when the status is `DELETED` |
| `status` | `SAME`, `CHANGED`, `DELETED` or `NEW`, as in `mapping.db` |
| `effective_date` | `YYYY-MM-DD`. The new rule applies from this date |
| `source` | Web link the mapping came from |

One old section that became several new ones gets one entry for each. The top of the file holds the
pack's name, its disclaimer, the two act codes, and `date_basis`, which says what the date means. For
criminal law it is the offence date. For income tax it is the first day of the tax year. `acts` lists
other names for each act, and `savings` describes when the old law still applies. Both are information
for people and for the extractor; the loader does not apply them.

## Commands

    python data/packs/pack_loader.py check data/packs/income_tax_2025_demo.json
    python data/packs/pack_loader.py build data/packs/income_tax_2025_demo.json
    python data/packs/pack_loader.py ask   data/packs/income_tax_2025_demo.json 80C 2025-04-01

`build` writes `data/packs/build/<pack_id>.db` with the same `section_mappings` and `sections` tables as
`mapping.db`, and every row starts unverified. The review page then lists it under "Database".

## Limits

- A pack's `sections` table holds only the sections named in the pack, so a section missing from it is
  not proof that the section doesn't exist. Don't use a partial pack to label citations `INVALID`.
- The extractor must recognise the pack's act names before it can score answers about that law.

## Where the demo rules came from

The pairs come from [ClearTax's old and new section table](https://cleartax.in/s/income-tax-act-2025-section-numbers-old-vs-new).
The new section numbers and headings were also checked on the Income Tax Department's pages for
[123](https://www.incometaxindia.gov.in/w/section-123-96), [126](https://www.incometaxindia.gov.in/w/section-126-96)
and [156](https://www.incometaxindia.gov.in/w/section-156-84). Those pages don't name the matching 1961
sections, so the pairing itself rests on ClearTax.
