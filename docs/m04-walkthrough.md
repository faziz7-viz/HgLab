# M04 — See where a paper is divided

M04 turns saved source passages into smaller, traceable pieces called **chunks**. It prepares text for later search; it does not search, make embeddings, or write research answers. HSD17B13 is our first test case. Gene and disease remain configurable, and this splitter works on other permitted papers too.

## Try it

Open [Library](http://127.0.0.1:3000/library) on this Mac. Select **Inspect** on the Paternostro paper and keep its full-text version selected.

1. Find **Token chunk preview**. Keep **Maximum tokens = 500** and **Overlap target = 75**. Select **Create or reuse chunk set**.
2. Read the count and exclusions. The saved P06 version produces **46 chunks**. Its three complex tables require review. “Full text” describes the acquired source coverage; it does not mean every table is usable or every scientific claim is checked.
3. Open chunks **29, 32 and 35**, the first, middle and final chunks of **Discussion**. They contain **403, 337 and 499** tokens, with **0, 75 and 75** tokens of overlap. Compare the chunk with its highlighted original excerpts. Paragraph IDs and character ranges show where each excerpt came from.
4. Inspect a short section such as **Methods / Genotyping**. It stays below the limit without being padded. Inspect the table exclusions and linked captions; excluded table content must not supply numerical findings.
5. Select **Create or reuse chunk set** again. The same source version and settings reuse the saved set. Choosing a different preset creates another set; the **Saved chunk sets** selector retains earlier configurations.

The separate illustrative fixture exercises safe tables with explicit headers. It is labeled **“Illustrative — not research evidence.”** and stays out of the real Library. Its repeatable check is `uv run --project services/api python scripts/m04_smoke.py` from the repository root. This checks three saved configurations in a disposable workspace and removes that fixture workspace afterwards.

## Week 2: chunking, in simple terms

A **token** is a small text unit used by the model's tokenizer. It may be a word, part of a word, or punctuation. We count actual tokens with the pinned `cl100k_base` tokenizer; 500 characters is not the same as 500 tokens.

A **chunk** is one piece of text that a later search can return. The splitter first tries paragraph boundaries, then sentences, then words, and finally individual Unicode code points when necessary. It stays inside a contiguous section. A limit of 500 means **at most 500**, not exactly 500. Keeping a paragraph intact can leave some space unused.

**Overlap** repeats the end of one chunk at the beginning of the next. This can keep a sentence or qualification near a boundary. The target of 75 is an upper bound: section changes, tables, and the need to include new text can reduce it. Repeated table headers have their own count and also consume the chunk's token budget.

The preview shows **With title + section** separately. That is the size of the prepared embedding input after adding context. The quoteable body remains unchanged, and no embedding request is made. The prepared input has its own hash and an 8,191-token safety limit.

| Choice | Benefit | Trade-off |
| --- | --- | --- |
| Smaller chunks | Later search can select a more specific passage | An explanation may be split across chunks |
| Larger chunks | More context can stay together | A returned passage may contain more unrelated text |
| More overlap | More context repeats across a boundary | More text must eventually be embedded, stored and returned |
| Preserve complete table rows and headers | Numbers retain their labels and units | A row or header that cannot fit needs review |

This is Week 2's **W2-B: Chunking / ChunkViz** idea: inspect the boundaries, rather than assuming a chosen size is good. Our fixture deliberately separates an illustrative claim from its qualification by more than 800 tokens. None of the three settings keeps them in one chunk. This is a boundary limitation; we have not measured a retrieval failure because retrieval is not built yet.

## Why the source comparison matters

A **source mapping** is a bookmark from a chunk back to an exact range in a saved source span. Offsets start at zero and exclude the ending position. The browser counts Unicode code points so a character such as 🧬 does not shift the highlight. Inserted paragraph separators are marked as formatting, not quotations.

An **immutable chunk set** records the source version, settings, tokenizer, parser and splitter versions. A fingerprint identifies each configuration and text. Changing the settings creates a new set without rewriting the old one. This makes later comparisons reproducible.

The checks verify exact text and locations, not scientific truth. A wrong parser interpretation can still damage meaning. That is why nested or otherwise unreliable tables are excluded, and why later evidence verification remains necessary.

## Questions for our walkthrough

- Why can a chunk contain 337 tokens when the maximum is 500?
- What can 75 tokens of overlap help with, and what can it fail to preserve?
- Why does changing settings create a new saved set?

Ask about any part that is unclear. M05 starts only after you confirm understanding and explicitly approve it.
