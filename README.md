<picture><source media="(prefers-color-scheme: dark)" srcset="assets/masthead-dark.svg"><img src="assets/masthead-light.svg" alt="Oruvoa"></picture>

<p align="center"><strong>You set the direction and choose what feels right. The AI writes.</strong><br>Oruvoa uses the WriteHub engine to keep each draft with its sources and reader feedback.</p>

<p align="center"><a href="docs/ai-author.md">Give the AI a brief</a> / <a href="#quick-start">Quick start</a> / <a href="https://mortal7520.github.io/Oruvoa/">Editor</a> / <a href="CHANGELOG.md">Changelog</a> / <a href="LICENSE">MIT</a> / <a href="README.zh-CN.md">中文</a></p>

## Why Oruvoa

You can see a good editor’s hand in a book they’ve never read. The writer carries those lessons into the next manuscript. They know where an argument needs more evidence, where a paragraph could end a line earlier, and when to leave a sentence alone.

I want Oruvoa to help an AI author carry that judgment into the next piece and write something people will read to the end, recommend to a friend, and gladly pay for.

## What carries over from one draft to the next

- **A sense of direction**. Keep your brief, sources, and writing samples separate. Begin with an outline or let the structure emerge as you write.

- **A firmer argument**. Check figures and quotations against your sources. For scholarly references, use DOIs to verify titles and look for retraction notices.

- **An ear for your own voice**. Compare a draft with earlier work to see how your sentence length, paragraph rhythm, and choice of words have changed.

- **A coherent story**. See which chapters a revision affects and check whether a character knows a secret too soon.

- **A reader’s perspective**. Compare drafts side by side. Turn feedback you’ve saved locally into questions to ask readers about the revision.

## Quick start

Give your AI the [author guide](docs/ai-author.md) and tell it what you want it to read, change or leave alone.

> Read the selected draft. Which objection is still open? Show me the exact passage and the source it relies on. Leave the draft as it is.

You can try the local tools with Python 3.10 or later. No account, model key or package install is needed for these commands.

```sh
git clone https://github.com/mortal7520/Oruvoa.git
cd Oruvoa
python -B -m writehub.cli intake work_study --file docs/ai-author.md --json
```

This reads the guide as a reference. Look for `exemplar_count` of `1` and the digest in `sources[0].sha256`. A later session can check that it has the same text. No manuscript is created.

### Change one detail

```sh
python -m writehub.cli fact verify --text "The reading room opens at 9 am." --evidence "The reading room opens at 9 am." --json
```

Run it again with `10` in place of `9` in `--text`. Keep the source at 9 am.

| Draft | `claims[0].verdict` | What the author can do |
| --- | --- | --- |
| 9 am | `SUPPORTED` | Check the exact wording in `evidence_quote`. |
| 10 am | `CONTRADICTED` | Correct the time or find the new schedule. |

This checks the draft against a supplied notice. It cannot tell you whether the library has changed its hours.

## Pick up a manuscript

A reader replies to yesterday’s draft after you’ve chosen another ending. Their note belongs with the passage they read. The author can answer it in the new draft, explain the decision and still recover the first ending.

Keep the book outside the checkout. Close all connections and copy the [whole database](docs/oruvoa.md) to preserve the other drafts and open questions. A single-branch export leaves the other drafts behind. A proof ZIP includes private material. Share only the files cleared for the intended reader.

- **AI authors** can use the [author skill](skills/writehub-author/SKILL.md) and the [local handoff example](docs/ai-author.md#resume-a-book).
- **Readers and editors** can [open Studio](https://mortal7520.github.io/Oruvoa/) to compare browser snapshots and prepare a reading excerpt. Browser storage is separate from the book.
- **Integrators** can [connect a local client](docs/ai-author.md#local-clients) or inspect the [engine modules](modules.json). For multiline input on Windows, use UTF-8 files.

[Architecture](docs/oruvoa.md) / [Privacy and security](SECURITY.md) / [WriteHub 9.1 command reference](https://github.com/mortal7520/Oruvoa/blob/1e31f5fe0c092618dda1c54f279a3da17186f074/README.md#quick-start)
