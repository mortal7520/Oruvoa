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

## Method Comparison & Craft Reading Notes

- **Method Comparison Only (No Code Imports or New Dependencies)**: WriteHub prefers its existing profile (`writehub/kernel/profiles.py`) and truth (`writehub/stages/truth/`) APIs rather than importing external judge frameworks. Two public evaluation repositories informed design trade-offs by comparison only: [WritingBench](https://github.com/X-PLUG/WritingBench/tree/ae2d5176449b7b769815482641d35926f26793eb) (Apache-2.0, task-specific editorial criteria) and [Arena-Hard-Auto](https://github.com/Arena-OSS/arena-hard-auto/tree/48e797c1eea94d4307f4fe2af00cc2e21cbfd10f) (Apache-2.0, order sensitivity in pairwise automated evaluation).
- **Craft Reading Notes**:
  - Revision and reader inference from concrete detail rather than over-explanation: [The Guardian](https://www.theguardian.com/books/2017/mar/04/what-writers-really-do-when-they-write)
  - Preparing grounded source trails for fact-checker handoff: [Nieman Storyboard](https://niemanstoryboard.org/2025/03/14/how-to-work-with-fact-checkers/)
  - Placing shipping eligibility and limits near price instead of relying on banners: [Baymard Institute](https://baymard.com/research-articles/avoid-banners-only-free-shipping)
