<picture><source media="(prefers-color-scheme: dark)" srcset="assets/masthead-dark.svg"><img src="assets/masthead-light.svg" alt="Oruvoa"></picture>

<p align="center"><strong>You set the direction and choose what feels right. The AI writes.</strong><br>Oruvoa uses the WriteHub engine to keep each draft with its sources and reader feedback.</p>

<p align="center"><a href="docs/ai-author.md">Give the AI a brief</a> / <a href="https://mortal7520.github.io/Oruvoa/">Editor</a> / <a href="#quick-start">Start</a> / <a href="https://github.com/mortal7520/Oruvoa/releases/latest">Releases</a> / <a href="LICENSE">MIT</a> / <a href="README.zh-CN.md">中文</a></p>

## Why Oruvoa

You can see a good editor’s hand in a book they’ve never read. The writer carries those lessons into the next manuscript. They know where an argument needs more evidence, where a paragraph could end a line earlier, and when to leave a sentence alone.

I want Oruvoa to help an AI author carry that judgment into the next piece and write something people will read to the end, recommend to a friend, and gladly pay for.

## What carries over from one draft to the next

- **A sense of direction**. Keep your brief, sources, and writing samples separate. Begin with an outline or let the structure emerge as you write.

- **A firmer argument**. Check figures and quotations against your sources. For scholarly references, use DOIs to verify titles and look for retraction notices.

- **An ear for your own voice**. Compare a draft with earlier work to see how your sentence length, paragraph rhythm, and choice of words have changed.

- **A coherent story**. See which chapters a revision affects and check whether a character knows a secret too soon.

- **A reader’s perspective**. Compare drafts side by side. Turn feedback you’ve saved locally into questions to ask readers about the revision.

## Get started

The browser editor saves local snapshots and exports Markdown. Source checks and long-form tools run locally with Python 3.10+.

[Start](#quick-start) / [Full documentation](#why-writehub-v910)

<details><summary>Try a first read without giving away the ending</summary>

Save a snapshot in Studio. Select the passage and choose **Craft → First Read**. Preview the text and its question before downloading. Any notes typed into the selected passage will be included. Only share the downloaded text.

On the snapshot the reader saw, open **Reading note**. Record who read it, what they said and what you want to keep or change. Then try the edit and compare both versions with **Diff / Restore**. A pause might be exactly what you wanted.

The note stays in this browser with that snapshot. It is excluded from the manuscript and the first-read file. Save a separate copy if you need it beyond the last 20 snapshots. Nothing is sent to readers automatically.

To reopen the brief and its sources, opt in under Brief for this scene. Use only a trusted device. Uncheck it to remove the stored copy.

</details>

<details><summary>Try it / Edit Chinese prose and preserve a Markdown link</summary>

Run this command at the root of the cloned repository. In this example, the Python CLI removes a stock opening and keeps the Markdown link intact.

```sh
python -m writehub.cli polish --text "值得注意的是，文中的 [原始资料](https://example.org/) 可以直接下载。" --no-oss --json
```

Selected fields from a run at [ba11fe0](https://github.com/mortal7520/Oruvoa/tree/ba11fe0c7752a5bca6c0c4e5a0253a73dffc5d38)

```json
{
  "polished_text": "文中的 [原始资料](https://example.org/) 可以直接下载。",
  "invariants_verified": true
}
```

</details>

---

## Why WriteHub v9.1.0

WriteHub v9.1.0 builds on the AST-enforced 5-layer / 6-stage architecture with localized (`en-US` / `zh-CN`) writing guidance, explicit verification boundaries, and conservative evidence-gated diagnostics that never remove author approval:

1. **Strict 5-Layer / 6-Stage Topology (AST-Enforced)**:
   - `L1 writehub/kernel/` — Domain contracts (`WritingTask`, `Diagnostic`, `StageResult`, `ArtifactBundle`), declarative 14-module / 32-slot manifest with 4-state contract checks (`READY` / `DETACHED` / `DEGRADED` / `MISSING_CONTRACT`), reverse-derived `UsedBy` blast radius, out-of-tree receipts and hash-chained changelogs, cached dialogue-aware `DocumentIR`, incremental CJK trigram SQLite FTS5 store, sanitizer, and AST layering auditor.
   - `L2 writehub/connectors/` — Fail-honest adapters for 25 local OSS binaries (parallel `ThreadPoolExecutor` + content-hash caching, zero silent truncation) plus 8 optional local sibling bridges (`WebSearchCrawl`, `CollabHub`, `AnchorWheel`, `Ego-Lite`, `CuaDriver`, `Gmail`, `cf`, `NotebookLM`).
   - `L3 writehub/stages/` — Six strictly isolated lifecycle stages with **zero cross-stage imports**: `intake`, `knowledge`, `truth`, `craft`, `longform`, and `publish`.
   - `L4 writehub/surfaces/` and `public/` — Thin unified `WriteHubService` facade, `wh` CLI, loopback HTTP `:5292` + `/.well-known/agent-card.json` A2A card, 12-tool MCP server, unified LSP (`wh lsp --engine writehub`), hooks, TUI, and a 4-stage Studio (`1. Brief` / `2. Truth` / `3. Craft` / `4. Publish`) with per-scene isolation.
2. **Deterministic Verification & Honest Diagnostics (Author Approval Always Required)**:
   - **Truth Stage**: Prompt-vs-evidence provenance boundary (`assignment_prompt` vs `evidence_text` plus exemplar isolation), deterministic 5-state claim checking preserving caveat clauses and CN/EN directional polarity (optional loopback local-LLM NLI assist only when explicitly opted in via `--local-llm`), token-similarity BibTeX/DOI matching, and 3-tier Retraction Watch + OpenAlex + Crossref checks. Nonidentical `SUPPORTED` wording still flags `needs_semantic_review: true` for human semantic review.
   - **Craft Stage**: Dialogue-exempt Chinese lint with soft/hard gate separation, 6-dimension Voice DNA drift, negation-aware structural checklist review, facts-only exemplar calibration, localized author self-check prompts, and conservative evidence- and invariant-gated `compare`, `pareto`, and `gepa` diagnostics.
   - **Longform & Publish**: Narrative craft facts and chapter propagation debts, unbounded multi-file `.md/.tex/.typ/.qmd` manuscript RTM, semantic format router (`pdf`, `docx`, `redline`, `epub`, `slides`, `wechat`, `screenplay`, `card`, plus legacy aliases), human-gated Draftbox (`cf`/`notebooklm`/`gmail`), and opt-in post-publish feedback recording. External submission or publishing outside WriteHub is always separate.
3. **Zero Runtime Dependencies & Safety Guards**:
   - Zero PyPI runtime dependencies (`dependencies = []`), zero copyleft licenses in deliverables, zero middle dots (`U+00B7`/`U+30FB`), zero silent finding truncations, and SSRF / CSRF / ReDoS / path-confinement hardening.

```mermaid
flowchart LR
    L1["L1 writehub/kernel\nContracts | Manifest 4-State | Cached IR + Dialogue | CJK FTS5 | AST Audit"]
    L2["L2 writehub/connectors\n25 Local OSS Engines (Parallel + Cached) | 8 Sibling Bridges"]
    S1["intake\nCapture / Recon / Prewrite / Recipes"]
    S2["knowledge\nKB Graph / AnchorWheel->CIPHER"]
    S3["truth\nProvenance / Deterministic Fact / Cite"]
    S4["craft\nCN Lint+Polish / 6D Voice / Compare+Pareto+GEPA"]
    S5["longform\nNarrative / World State / Manuscript RTM"]
    S6["publish\nSemantic Router / DOCX / EPUB3 / Draftbox / Telemetry"]
    L4["L4 writehub/surfaces + public/\nFacade | CLI | HTTP :5292 + A2A | 12 MCP | Unified LSP | 4-Stage Studio"]

    L1 --> L2
    L1 --> S1 & S2 & S3 & S4 & S5 & S6
    L2 --> S1 & S2 & S3 & S4 & S5 & S6
    S1 & S2 & S3 & S4 & S5 & S6 --> L4
```

## 25 Upstream OSS Engines + 8 Optional Sibling Bridges

All external engines and sibling bridges are declared in [modules.json](modules.json) (SPDX and SHA-256 metadata in [docs/provenance.json](docs/provenance.json)). Absent or detached providers degrade cleanly and report `status: "unavailable"` or `DEGRADED`.

| Layer | Engines / Bridges | Role in WriteHub v9.1.0 |
| --- | --- | --- |
| **Lint & QA (Parallel + Cached)** | `Harper`, `Vale` (8 Packs), `Lychee`, `AutoCorrect`, `rumdl`, `typos` | Parallel English grammar/style, broken-link/anchor verification, CJK typography, Markdown AST lint, typo autofix |
| **Convert & Publish** | `Weavon`, `Typst`, `Tinymist`, `Typlite`, `Tylax`, `zhconv-rs`, `resvg`, `Ink`, `Marp`, `Wenyan`, `Afterwriting` | Sandboxed universal conversion, GB/T 7714 PDFs, Typst/LaTeX/MD interop, SVG->PNG cards, slides, WeChat MP, screenplays |
| **Capture & Local GPU** | `MarkItDown`, `Defuddle`, `wsc`, `yt-dlp`, `llama.cpp`, `ffmpeg` | Multi-source capture, loopback local-LLM (`/v1/chat/completions`) and perplexity, read-aloud proofing, AV muxing |
| **Optional Sibling Bridges** | `WebSearchCrawl`, `CollabHub`, `AnchorWheel`, `Ego-Lite`, `CuaDriver`, `Gmail`, `cf`, `NotebookLM` | Live task recon, cross-family review status, sidebar edit diff -> CIPHER auto-learning, human-gated draftbox CLIs |

## Quick Start

Requires **Python 3.10+** only (zero pip dependencies).

```bash
git clone https://github.com/mortal7520/Oruvoa.git
cd Oruvoa
python -m writehub.cli fact verify --text "The reading room opens at 9 am." --evidence "The reading room opens at 9 am." --json
```

Look for `SUPPORTED` in `claims[0].verdict`. Change the opening time to `10` in `--text` alone and run it again. You’ll see `CONTRADICTED` and the original wording in `evidence_quote`.

Run the commands below individually. Substitute your draft, source notes and bibliography for `draft.md`, `notes.md` and `refs.bib`. Check the notes path first. If the file is missing, `--evidence` treats the filename as source text. Some commands require extra tools or network access.

```bash
# 1. Inspect 14 converged modules, 25 local OSS engines and 8 sibling bridges
python -m writehub.cli module doctor --json

# 2. Lint with parallel Harper + Vale 8-Pack + AutoCorrect + rumdl + typos + Lychee + SARIF 2.1.0
python -m writehub.cli lint --file draft.md --domain technical_doc --links --sarif

# 3. Deterministic fact verification and live scholarly citation/retraction check
python -m writehub.cli fact verify --file draft.md --evidence notes.md
python -m writehub.cli fact cite --file refs.bib --live-cite

# 4. Unbounded multi-file manuscript RTM audit (.md/.tex/.typ/.qmd)
python -m writehub.cli manuscript .

# 5. Semantic publish (pdf, docx, redline, epub, slides, wechat, screenplay, card)
python -m writehub.cli publish docx --file draft.md --out draft.docx
python -m writehub.cli publish pdf --file draft.md --out draft.pdf

# 6. Start the 4-stage local Studio UI + MCP + A2A Agent Card
python -m writehub.cli serve --host 127.0.0.1 --port 5292
```

### Windows Multiline Input

On Windows, pass multiline drafts via UTF-8 `--file`, and pass multiline `--evidence` and `--prompt` inputs as existing short local UTF-8 file paths. This works with `wh.cmd` without switching launchers, as well as with `python -m writehub.cli` or wheel-installed `wh.exe` / `write-hub.exe`.

Avoid passing multiline content inline in `--text`, `--evidence`, or `--prompt` through batch wrappers such as `wh.cmd`, even from a subprocess argument list. Inline newlines in any of those batch arguments can silently drop lines after the first and discard later options, even `--file`, finishing with zero claims and exit code `0`. If you must pass multiline arguments inline, call `python -m writehub.cli` or wheel-installed `wh.exe` / `write-hub.exe` directly.

```powershell
python -m writehub.cli audit --file "draft.md" --evidence "notes.md" --domain business_memo --locale en-US --json
```

You can also supply a draft via redirected UTF-8 `stdin` when you omit both `--file` and `--text`. Configure explicit UTF-8 I/O on both sides instead of relying on the default Windows shell encoding.

## v9.1.0 Workflows (US English)

Supported canonical profile domains: `technical_doc`, `academic`, `editorial_wechat`, `launch_marketing`, `ecommerce_ad`, `medical_clinical`, `gov_official`, `legal_patent`, `business_memo`, `fiction_novel`, `screenplay_av`, and `everyday_bilingual` (aliases such as `tech_security_report`, `newsletter`, `landing_page`, `ecommerce_listing`, and `novel_male` also resolve via `writehub/kernel/profiles.py`). Explicit locales are `en-US` and `zh-CN` (auto-detected from text and domain when `--locale` is omitted).

### 1. Prewrite & Opt-In Feedback (`intake prewrite`, `telemetry`)

- `intake prewrite` (or `editorial prewrite`) accepts `--topic`, `--domain`, `--locale`, `--audience`, `--platform`, `--prompt`, `--evidence`, and `--target-words`. It keeps the assignment goal, author brief, and writer-supplied evidence (`pending_verification`) strictly separated.
- To plan without suggested sections, pass `--no-outline` to either prewrite command, select Brief only in Studio, or send `include_outline: false` over HTTP or MCP. By default, suggested sections remain enabled. Turning them off empties `sections` while keeping the brief, sources, reader questions and selected feedback in `outline_markdown`.
- URL capture saves a reference by default. With live tools enabled, capture and recon share the WSC single-page HTTP reader. Check `fetch.status` for restrictions, damaged text and empty responses. Failed pages produce no note or exemplar. Older readers may omit quality flags. Check the original page before quoting.
- Optional `--feedback-doc-id` is a separate prewrite flag and **requires an explicit non-blank `--platform`**. When provided, prewrite reads up to **50** recent local telemetry records for that `doc_id` and `platform` pair to append human retest questions only.
- `telemetry record` and `telemetry analyze` (`--doc-id`, `--platform`, `--metrics`, `--comments`) are strictly **opt-in, noisy, and never treated as evidence**. Rate metrics (`completion_rate` and `ctr`) accept decimals in `[0, 1]` or explicit percent strings such as `"75%"` (not bare `75`, which is rejected into `ignored_invalid_metrics`), and averages are reported as unweighted record means (`unweighted_record_mean`).
- `intake prewrite` does **not** support `--title`, `--genre`, `--style`, `--word-count`, or `--language`. Use `--topic`, `--prompt`, `--target-words`, and `--locale` instead. Unknown `--domain` values such as `article` fall back to `everyday_bilingual`. For fiction, `fiction_novel` resolves to `profile_id=fiction_novel` and `profile_family=fiction` (the aliases `novel` and `fiction` also work in this change, while older `9.1.0` releases should use canonical `fiction_novel`):

```bash
python -m writehub.cli intake prewrite --domain fiction_novel --locale zh-CN --platform 起点 --topic 雨夜来客 --json
```

### 2. Audit, Deterministic Fact Checks & Reader Check (`audit`, `editorial reader_check`)

- `audit.review_summary` separates coverage from evidence status. `passed=true` means the automated checks run found no blocking issue. It can accompany lint alone, missing evidence, abstentions or pending semantic review. Check meaning, caveats and citations against the source. Reader prompts are self-checks. Prewrite loads recorded feedback only on request. Audit grants no publication approval.
- `audit` accepts `--file` / `--text`, `--domain`, `--evidence`, `--prompt`, `--audience`, `--locale`, `--platform`, `--bib`, `--oss`, `--links`, `--live-cite`, `--sarif`, `--rdjsonl`, and `--strict-review`.
- **Checks appear only when actually run**: `executed_checks` and `reader_check.machine_checked_scope` list only checks that ran (`lint`, `fact_verify`, `provenance_boundary`, `cite_check`, `dynamic_rubric`) and omit skipped or detached stages. Standalone `editorial reader_check` returns `mode: "static_prompts_only"` with no `machine_checked_scope`.
- **The fact verifier is deterministic**: it checks scoped numbers, units, comparatives, polarity, and caveat clauses without inventing a semantic score. Original caveats from the evidence must survive in the draft, and unrecognizable wording goes to manual review (`needs_semantic_review: true` whenever supported wording is not an exact match, or unverified/abstained when deterministic matching cannot verify it).

### 3. Evidence-Gated Compare, Pareto & GEPA (`editorial compare`, `gpu pareto`, `gpu gepa`)

- `editorial compare` (`--file` / `--text`, `--draft-b`, `--evidence`, `--source-text`, `--domain`) and `gpu pareto` (`--candidates`, `--evidence`, `--source-text`, `--domain`) perform conservative, evidence- and invariant-gated diagnostics with no heuristic style voting. `editorial compare` explicitly returns `semantic_judge_required: true` and `semantic_endorsement: false`; `gpu pareto` reports `selection_status` and `recommended_index` instead (those two keys are compare-specific).
- Pass `--source-text` whenever there is an original draft to protect. Explicit `source_text` is strict: besides keeping frontmatter and protected spans (code blocks, math) intact, any changed source requires human review (`source_revision_requires_review`), even if only one word or condition changes. Without a supplied original (`--source-text` omitted), exact deterministically supported drafts can still receive a diagnostic pick.
- **Conservative diagnostic choices**: within the strict `source_text` rule above, a diagnostic pick requires a non-empty draft with intact source invariants, zero blocking built-in domain lint findings (soft/review/advisory items and external OSS lint are not gated here), and claims deterministically supported by exact matching prose (no `needs_semantic_review`, no caveat drops, no unverified/contradicted/abstained claims).
- **Uncertain ties, abstentions & GEPA candidate retention**: `compare` returns `winner: "tie"` when evidence is missing, truth is detached, neither draft is verified, or both drafts are supported/verified and need human semantic review. `pareto` abstains (`recommended_index: null`) on missing evidence, detached truth, unverified or nonidentical wording, multiple viable frontier candidates, or pairwise cycles. `gpu gepa` (`--file`, `--evidence`, `--domain`, `--rounds`, `--local-llm`) evaluates rewrites against the original draft as strict `source_text`: generated suggestions remain candidates for the author, the original text is retained in `best_text`, and there is no automatic replacement with a changed rewrite. Unresolved verifier-backed runs return `preserved_original_uncertain` with `recommended_label: null` (no false endorsement), and hard-failed originals return `ok: false` (`all_candidates_failed_gate` or `original_failed_no_verified_candidate`) with `recommended_label: null` (a hard-failed draft is never recommended).
- **Legacy standalone numeric-only diagnostic exceptions**: CLI/service calls always wire the deterministic fact verifier. Only direct standalone Python helper calls with `verify_fn=None` can hit the legacy numeric-only diagnostic exceptions: `compare_drafts_style_controlled` against bare numeric-only evidence (`bare_numeric_coverage_diagnostic`), or `pareto_rank_candidates` with numeric evidence and caller-supplied `fact_preservation` scores (`unverified_scored_numeric_diagnostic`, requiring exact unmasked evidence match). Neither carries semantic endorsement.
- None of these commands removes author approval, and external submission or publishing outside this tool is separate.

### Natural Example (US English)

```bash
# 1. Record opt-in reader feedback (rates use 0..1 or "75%", never bare 75)
python -m writehub.cli telemetry record \
  --doc-id launch-notes-v1 --platform github \
  --metrics '{"completion_rate":"75%","ctr":0.12}' \
  --comments '["Setup step 2 was unclear"]'

# 2. Generate a localized prewrite outline with separate optional feedback scope
python -m writehub.cli intake prewrite \
  --topic "CLI Cache Release Notes" --domain launch_marketing --locale en-US \
  --audience "backend maintainers" --platform github \
  --feedback-doc-id launch-notes-v1 \
  --prompt "State exact scope and rollout steps" \
  --evidence notes.md --target-words 700

# 3. Audit the draft against supplied evidence and brief
python -m writehub.cli audit \
  --file draft.md --domain launch_marketing --locale en-US \
  --audience "backend maintainers" --platform github \
  --prompt "State exact scope and rollout steps" --evidence notes.md

# 4. Compare two revisions while protecting original frontmatter and code spans
python -m writehub.cli editorial compare \
  --file draft_a.md --draft-b draft_b.md \
  --evidence notes.md --source-text orig.md --domain launch_marketing

# 5. Rank candidates conservatively or run GEPA (rank-only unless --local-llm is passed)
python -m writehub.cli gpu pareto \
  --candidates candidates.json --evidence notes.md --source-text orig.md --domain launch_marketing
python -m writehub.cli gpu gepa \
  --file draft.md --evidence notes.md --domain launch_marketing --rounds 2
```

## Public Offline Mode vs Local-Only Server

- **Public Static / Offline Browser Mode** (`public/` on GitHub Pages or when `:5292` is stopped): supports Scenes, browser `localStorage` Snapshots, Export `.md`, and local Selection Diff without a backend.
- **Local-Only Server (`python -m writehub.cli serve --host 127.0.0.1 --port 5292`)**: required for the 25 local OSS engines, SQLite store, local KB search/graph, CIPHER rules, opt-in telemetry, `/api/*`, `/mcp`, and live sandboxed HTML/SVG/PNG/PDF/DOCX/EPUB preview and export. Filesystem mutations and external publish confirmations (`bind`, `drift`, `load_retractions`, `wenyan_publish`, module/slot/memory edits) stay CLI and stdio MCP only.

### Manual Studio Regression Recipe

No extra browser test framework is required to verify per-scene isolation in the local Studio:

1. Start `python -m writehub.cli serve --host 127.0.0.1 --port 5292` and open `http://127.0.0.1:5292/`.
2. In Scene A, write draft text, fill **1. Brief** (`Assignment Goal / Brief`, `Locale`, `Platform`, `Audience`, and optional `Feedback Doc ID`), and fill **2. Truth** (`Supplied Evidence Material` and `References / BibTeX / DOIs`).
3. Click **+ Scene** to create Scene B. Confirm that Brief, Evidence, and Bibliography fields are all blank in Scene B, and run **Grounded Outline** or **Full Audit + Provenance** in Scene B to confirm it cannot submit Scene A's brief, evidence, or bibliography.
4. Click Scene A in the **Scenes** list. Confirm Scene A's draft, Brief, Evidence, and Bibliography are restored, then open **4. Publish** and click **Preview WeChat** or **Preview PDF/SVG** to confirm the sandboxed preview renders Scene A.
5. With Scene A's preview open, switch to Scene B (or click **+ Scene**) and confirm the preview clears and hides immediately; return to Scene A, re-render the preview, and edit Scene A's title or body to confirm the stale preview clears and hides immediately.
6. Throttle or delay `/api/publish` (e.g., via browser DevTools Network throttling), trigger **Preview WeChat** / export (or **CriticMarkup** in Selection Surgery) on Scene A, and while the request is pending either switch scenes (including A -> B -> A) or edit Scene A's title/body. Confirm the delayed response does not populate a stale preview, trigger a stale download, or apply a stale diff.
7. Throttle or delay `/api/fact` and `/api/audit`, start **5-State Fact Check** or **Full Audit + Provenance** on Scene A, and while pending edit the draft body, title, or **2. Truth** evidence / **1. Brief** fields (or switch scenes A -> B -> A). Confirm the delayed response (success or error) is discarded and does not overwrite current diagnostics.
8. Throttle or delay `/api/polish` and `/api/publish` (`critic_diff`): start **Polish Selection** in Scene A then click **+ Scene** to switch to Scene B, confirming a delayed `changed: false` response does not render `"Already Clean"` or a stale diff in Scene B; then open a diff in Scene A, click **CriticMarkup**, and edit the document title while pending to confirm the stale CriticMarkup result does not appear and the stale diff closes safely.

### MCP Server Configuration (12 Tools + SEP-1865 Studio Resource)

```json
{
  "mcpServers": {
    "write-hub": {
      "command": "python",
      "args": ["-m", "writehub.cli", "mcp"],
      "env": {
        "PYTHONUTF8": "1",
        "PYTHONPATH": "/path/to/Oruvoa"
      }
    }
  }
}
```

## Architecture, Benchmark Scope & Security Gates

Start with the [Oruvoa architecture and offline author walkthrough](docs/oruvoa.md). The checks below cover the WriteHub engine.

Verified on **Ubuntu and Windows** across **Python 3.10 and 3.12**:

```bash
python -m writehub.cli arch-audit --strict --json   # 5-layer AST guard, 0 cross-stage imports, 0 tombstones, UI safety
python -m writehub.cli module verify --json         # 14/14 4-state contract verification + out-of-tree receipt
python -m writehub.cli eval --strict --json         # offline golden fixtures (style, deterministic claims, citations, invariants)
python -m writehub.cli bench --iterations 60 --json # core lint timings only (add --oss to include OSS lint subprocess timings)
python -m writehub.cli sanitize . --strict --json   # 0 personal paths, secrets, copyleft markers, or middle dots
python -m unittest discover -s tests -p "test_*.py" -v
```

- **Benchmark Scope**: `wh bench` reports core lint timings only (`measurement_scope: "core_lint_only"`, `use_oss=False`, short-document cold/warm/unseen-batch timings) unless `--oss` is passed (`core_lint_and_oss_subprocesses`).
- **Hardened Local HTTP (`127.0.0.1:5292`)**: Loopback `Host`, `Origin`, `Sec-Fetch-Site`, `application/json` CSRF guards, CSP + `X-Frame-Options: DENY`, sandboxed `<iframe sandbox="">` live preview, confined `/mcp` parity, and sandboxed `weavon`/`lychee`/`resvg`/`inklecate` invocations. See [SECURITY.md](SECURITY.md).
- **Pre-Refactor Archive**: The earlier v1-v6 monolith is preserved immutably at [`archive/v6-monolith`](https://github.com/mortal7520/Oruvoa/tree/archive/v6-monolith).

## Method Comparison & Craft Reading Notes

- **Method Comparison Only (No Code Imports or New Dependencies)**: WriteHub prefers its existing profile (`writehub/kernel/profiles.py`) and truth (`writehub/stages/truth/`) APIs rather than importing external judge frameworks. Two public evaluation repositories informed design trade-offs by comparison only: [WritingBench](https://github.com/X-PLUG/WritingBench/tree/ae2d5176449b7b769815482641d35926f26793eb) (Apache-2.0, task-specific editorial criteria) and [Arena-Hard-Auto](https://github.com/Arena-OSS/arena-hard-auto/tree/48e797c1eea94d4307f4fe2af00cc2e21cbfd10f) (Apache-2.0, order sensitivity in pairwise automated evaluation).
- **Craft Reading Notes**:
  - Revision and reader inference from concrete detail rather than over-explanation: [The Guardian](https://www.theguardian.com/books/2017/mar/04/what-writers-really-do-when-they-write)
  - Preparing grounded source trails for fact-checker handoff: [Nieman Storyboard](https://niemanstoryboard.org/2025/03/14/how-to-work-with-fact-checkers/)
  - Placing shipping eligibility and limits near price instead of relying on banners: [Baymard Institute](https://baymard.com/research-articles/avoid-banners-only-free-shipping)
