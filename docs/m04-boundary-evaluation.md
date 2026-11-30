# M04 boundary comparison

Observed October 31, 2026, 16:20:18 UTC. Run: `uv run --project services/api python scripts/m04_smoke.py`. The fixture is **Illustrative — not research evidence.** Its source is `services/api/tests/fixtures/chunk_boundaries.json`; complete sanitized measurements and inspected chunk IDs are in [M04 verification](m04-verification.json).

## Same source, three configurations

All three configurations preserve all **15,526 included source code points**, reconstruct exact mapped text, keep section boundaries, and exclude the same legacy table with uncertain headers. The excluded table contains 27 code points. Parser separators outside source spans are outside this coverage denominator.

| Maximum / overlap | Chunks | Chunk-body tokens | Prepared input tokens | Narrative overlap tokens | Repeated header tokens | Repetition ratio |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 300 / 50 | 19 | 3,601 | 3,869 | 450 | 18 | 13.00% |
| **500 / 75** | **13** | **3,442** | **3,625** | **300** | **9** | **8.98%** |
| 800 / 100 | 10 | 3,333 | 3,474 | 200 | 0 | 6.00% |

Prepared input adds the title and section to each body. The repetition ratio is `(measured narrative overlap + measured repeated headers) / total chunk-body tokens`. Token counts depend on the exact string and are not additive, so this is a comparison measure, not a claim about unique token coverage or billed cost. No embedding request was made.

The 500/75 fixture's long-section first/middle/final chunks contain 485/489/369 tokens with 0/75/75 overlap. Its short section contains 13 tokens. Its safe table divides into two complete row groups containing 499 and 148 tokens; the second repeats a 9-token header containing the unit `mmol/L`. Headers and rows map to their original, sometimes noncontiguous, ranges. Captions and footnotes retain the table ID as separate context. The unsafe table is excluded; its linked context stays visible but quantitatively ineligible.

The saved fixture set IDs were:

- 500/75: `9ff0e702-c176-5fd5-8eee-b95572f884a6`
- 300/50: `b00fff7e-d7ed-5ed8-a95f-62ce4028d84c`
- 800/100: `6539cc86-9e71-5c28-a6c4-7b64483e42ff`

All chunk samples are in the verification record. All three sets coexisted. Rebuilding each reused its full saved payload, and rereading every prior detail confirmed no changes. The disposable workspace and its temporary artifacts were then removed; these IDs are historical check evidence, not live Library links.

## Boundary limitation

The fixture's illustrative claim and limiting qualification are separated by **1,991 tokens** in one section. No tested configuration contains both in one chunk. All source text survives, yet a later search returning only one chunk could omit the qualification. This is a measured boundary limitation, not a measured retrieval failure. Retrieval recall, ranking, answer faithfulness, provider cost and graph/vector comparisons remain untested in M04.

The prefix-fit search always remeasures the exact emitted text. Because BPE token counts can change nonmonotonically as characters are appended, its efficient search may choose a shorter valid prefix than the longest possible fit. The hard limit and complete source coverage still hold.

## Real first-paper check

P06's pinned full-text version produces **46 chunks**, **8,005 body tokens** and **10,049 prepared-input tokens** at 500/75. The largest chunk has 499 tokens. Narrative overlap totals 450 tokens; there are no repeated table headers because all three complex tables are excluded. All 27,783 included source code points are covered; 4,388 table code points are explicitly excluded. These are parsing/chunking measurements, not biomedical findings.

Native Safari inspection checked the first/middle/final Discussion chunks (29/32/35 in the interface), the short Genotyping section, and a restricted table caption against original excerpts. The fixture's safe row groups and changed configurations were inspected through production-service output and the repeatable verification script, not through a fixture added to the real Library.

Keep 500/75 as the initial baseline. This small fixture does not establish an optimal size; later authorized retrieval evaluation must use actual questions and source judgments.
