# M12: a versioned research brief

The Brief screen turns a saved paper review into a traceable local artifact. It keeps the original question, filters, source versions, claim identities, count assessment and run configuration. Saving an edit creates a new revision; it does not overwrite the earlier one.

## Open and inspect

Start the local databases, API and web using README. Viewing an existing review or brief does not require either background worker. Open [the saved source review](http://127.0.0.1:3000/evidence?run=d7a442ab-8b64-4b91-ba93-fa5df6f4636f), then choose its Create brief action. The separate illustrative example remains labeled and cannot produce a research export.

[Open the verified saved brief](http://127.0.0.1:3000/brief?brief=ed89fa35-c92b-4b01-9a59-3aa81f8da76b). Revision3 restores the exact original supported wording and has a new machine check. Revision2 is the explicitly labeled synthetic acceptance-test edit; its unsupported statement remains a draft and is not a research conclusion. Revision1 demonstrates the unchanged original historical artifact. [Verification evidence](m12-verification.json) records exact revision and export hashes.

A brief has eight server-rendered sections: question and scope, concise answer, supporting evidence, conflicting or limiting evidence, overlap and counting limits, unresolved questions, references, and method and provenance. Its reference numbers resolve to the same document, version, metadata revision and exact passage as Evidence. Inspect a citation to compare the source text. Original context counts are labeled separately from selected evidence and cited documents. No count establishes independent studies or unique participants.

## Draft, verified and reviewed

A newly saved revision is draft. Reverify checks its original evidence basis, exact previously supported wording, citations and count rules again. M12 does not make a fresh language-model call to judge rewritten text. An edited scientific claim, arbitrary notes or unchecked original model context remains unresolved. To support genuinely new wording, create a new source review that supports it.

Passing those conservative machine checks permits a verified export for that exact revision. It does not establish scientific completeness, therapeutic benefit or expert approval. Local human attestation is a separate, explicit action bound to a passed check; the app does not authenticate an expert identity. The agent has not performed that action on real research.

Editing a verified revision makes the new revision draft. Even restoring the exact old wording requires a new check. Historical revisions retain their own checks and cannot silently inherit a later review. An unsupported revision can still be exported as a clearly labeled draft with its unresolved issues.

## Export and recover

Choose Markdown for readable text and JSON for the manifest. Both carry immutable provenance; the manifest binds the Markdown bytes for the same revision, mode and check basis. Downloads are reread and checksum-checked. Original downloaded files outside the app cannot be recalled if a source is later removed.

Source withdrawal withholds scientific content and downloads, purges saved content, and retains minimal audit identities. It also applies to non-cited documents that the canonical original evidence depends on. The app does not silently relax filters or reconstruct missing source text.

If a save response is lost, the app retains its original request key. Retry requires the exact submitted content. Resolve saved request can instead confirm the committed operation using an identity-only receipt, or retire the key so a delayed request cannot create a duplicate. Resolution does not submit a replacement operation. Any recovered scientific content is fetched and checked separately; browser storage does not retain the submitted prose.

Native browser access is unavailable in the agent environment. Automated component/controller and local HTTP evidence do not establish desktop layout, narrow-screen layout, keyboard behavior, hydration or a browser download. Those checks remain explicitly untested.
