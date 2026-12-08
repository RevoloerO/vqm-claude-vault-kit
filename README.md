# vqm-claude-vault-kit

**Version 0.1** · An Obsidian second brain that an AI agent maintains, with a lint script that checks its work.

You drop sources into an inbox and ask questions. A Claude agent, following the skill in this repo, compiles them into linked notes, keeps the indexes and the change log, and answers from the notes. A stdlib-only Python script checks the vault so the agent's claims are verified by code, not by eye.

## Why this design
- **Raw → compiled:** the inbox (`raw/`) holds unprocessed items; the vault holds only compiled knowledge. Ingested items are deleted once `log.md` records their origin.
- **Indexes and an append-only log:** the agent reads `index.md` first and opens only the notes it needs, so context stays small. Every change is a line in `log.md`.
- **Verify by script:** links, frontmatter, staleness, duplicates and misplaced code are checked by `vault_lint.py`. Bulk changes need a backup plus a before/after snapshot diff.
- **Diagnose before fixing:** the agent reports a problem and its source and waits for approval, instead of patching symptoms.
- **The human decides:** doubtful notes go to `_review/`, which the agent never edits. Decisions are immutable: a new decision is a new note.
- **Text over images:** knowledge is stored as text, which an AI can search, diff and turn into diagrams when needed.

## Layout
```
skill/SKILL.md               agent instructions (Claude skill)
scripts/vault_lint.py        lint, snapshot, diff, backup
vault.config.example.json    paths, folders, statuses, skipped dirs
template/                    starter vault: CLAUDE.md, index.md, log.md, raw/, _review/
```

## Quick start
1. Copy `template/` into a new Obsidian vault.
2. Copy `vault.config.example.json` to `vault.config.json` and set your paths and folders.
3. Install `skill/SKILL.md` as a Claude skill.
4. Run a check: `python scripts/vault_lint.py lint "/path/to/vault" --config vault.config.json`

## Known issues (v0.1)
- Image embeds are reported as broken links: the link index covers `.md` files only.
- Text inside code blocks (for example Dataview or template code) can be read as links.
- Moving a note does not update the links that point to it; the move rule needs a backlink step.

## License
MIT
