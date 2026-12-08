# Changelog

## 0.2 - 2026-12-08
- Links: images and other files count as link targets; text in fenced and inline code is skipped, including fences inside callouts (`> ```dataview`).
- Extra frontmatter fields are judged by use (Obsidian built-ins, Dataview/DataviewJS reads, shared by `min_shared` notes) and reported as `unqueried_fields`; `allow_fields` and `deny_fields` override.
- `index.md` required only in folders with `index_min_notes` or more notes.
- New status `evergreen` for hubs; never reported as stale.
- Skill: moving or renaming a note rewrites its backlinks in the same change.

## 0.1 - 2026-12-07
First public version, generalized from a personal vault in daily use.
- Skill: ingest, query and lint operations; diagnose-before-fix and verify-by-script rules.
- `vault_lint.py`: lint, snapshot, diff, backup. Settings moved to `vault.config.json`.
- Vault template: `CLAUDE.md`, `index.md`, `log.md`, `raw/`, `_review/`.
- Known issues listed in the README.
