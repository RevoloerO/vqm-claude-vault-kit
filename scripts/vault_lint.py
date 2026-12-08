#!/usr/bin/env python3
"""vault_lint.py - checks for an LLM-maintained Obsidian vault (vqm-claude-vault-kit v0.2).
Read-only except `backup`, which writes one zip. Stdlib only; Windows, macOS, Linux.

  python vault_lint.py lint     VAULT [--config vault.config.json] [--today YYYY-MM-DD] [--stale-days N] [--json]
  python vault_lint.py snapshot DIR OUT.json         # hash every file under DIR
  python vault_lint.py diff     BEFORE.json AFTER.json
  python vault_lint.py backup   VAULT ZIP             # zip VAULT, then re-open the zip and compare counts

Settings come from vault.config.json (see vault.config.example.json); defaults below apply if absent.
"""
import argparse, datetime as dt, hashlib, json, re, sys, zipfile
from collections import defaultdict
from pathlib import Path

DEFAULTS = {
    "raw_dir": "raw", "review_dir": "_review",
    "skip_dirs": [".obsidian", ".trash", ".git"],
    "fields": ["description", "status", "updated"],
    "statuses": ["active", "done", "idea", "reference", "evergreen"],
    "stale_days": 60,
    "code_ext": [".py", ".js", ".jsx", ".ts", ".tsx", ".cs", ".exe", ".dll"],
    "code_names": ["package.json", "node_modules", ".git"],
    "outside_vault": [],
    "allow_fields": [], "deny_fields": [],
    "min_shared": 2, "index_min_notes": 3,
}
BUILTIN_FIELDS = {"tags", "tag", "aliases", "alias", "cssclasses", "cssclass", "publish", "permalink"}
SPECIAL = {"index.md", "log.md", "claude.md"}
SKIP_DIRS, STATUSES, FIELDS, CODE_EXT, CODE_NAMES, CFG = set(), set(), (), set(), set(), dict(DEFAULTS)
ALLOW_FIELDS, DENY_FIELDS, MIN_SHARED, INDEX_MIN_NOTES = set(), set(), 2, 3


def load_config(path):
    global SKIP_DIRS, STATUSES, FIELDS, CODE_EXT, CODE_NAMES, CFG
    global ALLOW_FIELDS, DENY_FIELDS, MIN_SHARED, INDEX_MIN_NOTES
    cfg = dict(DEFAULTS)
    candidates = [Path(path)] if path else [Path.cwd() / "vault.config.json",
                                             Path(__file__).resolve().parent / "vault.config.json"]
    for c in candidates:
        if c.is_file():
            cfg.update(json.loads(c.read_text(encoding="utf-8")))
            break
    else:
        if path:
            sys.exit(f"config not found: {path}")
    CFG = cfg
    SKIP_DIRS = set(cfg["skip_dirs"]) | {cfg["raw_dir"], cfg["review_dir"]}
    STATUSES = set(cfg["statuses"]); FIELDS = tuple(cfg["fields"])
    CODE_EXT = {e.lower() for e in cfg["code_ext"]}; CODE_NAMES = set(cfg["code_names"])
    ALLOW_FIELDS = set(cfg["allow_fields"]); DENY_FIELDS = set(cfg["deny_fields"])
    MIN_SHARED = int(cfg["min_shared"]); INDEX_MIN_NOTES = int(cfg["index_min_notes"])
    return cfg


WIKILINK = re.compile(r"!?\[\[([^\]|#^]+)(?:[#^][^\]|]*)?(?:\|[^\]]*)?\]\]")
MDLINK = re.compile(r"\]\(([^)#\s]+\.md)(?:#[^)]*)?\)")
Q = r"[ \t]*(?:>[ \t]?)*"  # optional indent and blockquote/callout "> " prefix
FENCE = re.compile(r"^" + Q + r"(```|~~~).*?^" + Q + r"\1[^\n]*$", re.S | re.M)
INLINE_CODE = re.compile(r"`[^`\n]*`")
QUERY_FENCE = re.compile(r"^" + Q + r"(```|~~~)\s*(dataviewjs|dataview)\b(.*?)^" + Q + r"\1", re.S | re.M)
INLINE_QUERY = re.compile(r"`\$?=([^`\n]*)`")
TOKEN = re.compile(r"[A-Za-z_][\w-]*|\"[^\"\n]+\"|'[^'\n]+'")


def strip_code(text):
    """Remove fenced and inline code so code (Dataview, templates) isn't read as links."""
    return INLINE_CODE.sub("", FENCE.sub("", text))


def query_tokens(notes, scripts):
    """Words that Dataview/DataviewJS code in the vault uses (DQL is case-insensitive)."""
    toks = set()
    chunks = [(m.group(2), m.group(3)) for t in notes.values() for m in QUERY_FENCE.finditer(t)]
    chunks += [("dataview", m.group(1)) for t in notes.values() for m in INLINE_QUERY.finditer(t)]
    chunks += [("dataviewjs", t) for t in scripts]
    for lang, code in chunks:
        for tok in TOKEN.findall(code):
            tok = tok.strip("\"'")
            toks.add(tok)
            if lang == "dataview":
                toks.add(tok.lower())
    return toks


def walk(vault):
    for p in sorted(vault.rglob("*")):
        rel = p.relative_to(vault)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        yield p, rel


def frontmatter(text):
    if not text.startswith("---"):
        return None, text
    lines = text.splitlines()
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            fm = {}
            for ln in lines[1:i]:
                if ":" in ln and not ln.startswith((" ", "\t", "-")):
                    k, v = ln.split(":", 1)
                    fm[k.strip()] = v.strip().strip('"').strip("'")
            return fm, "\n".join(lines[i + 1:])
    return None, text


def first_line(body):
    for ln in body.splitlines():
        s = ln.strip()
        if s:
            return s
    return ""


def copied_looking(desc, body):
    d = desc.strip()
    if not d:
        return "empty"
    if d.startswith(("#", ">", "[!", "- ", "* ", "|")):
        return "starts like markdown (heading, callout, list or table)"
    if re.search(r"\S+ > \S+ > \S+", d):
        return "looks like a breadcrumb"
    fl = re.sub(r"^[#>\-*\s]+", "", first_line(body))
    if fl and (d == fl or (len(d) > 25 and fl.startswith(d[:25]))):
        return "matches the note's first line"
    return None


def lint(vault, today, stale_days):
    notes, folders_with_index, all_dirs = {}, set(), set()
    code_hits, by_name = [], defaultdict(list)
    attachments, scripts = defaultdict(list), []
    for p, rel in walk(vault):
        if p.is_dir():
            all_dirs.add(rel)
            if p.name in CODE_NAMES:
                code_hits.append(str(rel))
            continue
        if p.name in CODE_NAMES or p.suffix.lower() in CODE_EXT:
            code_hits.append(str(rel))
        if p.suffix.lower() == ".js":
            scripts.append(p.read_text(encoding="utf-8", errors="replace"))
        if p.suffix.lower() != ".md":
            attachments[rel.as_posix().lower()].append(rel)
            attachments[rel.name.lower()].append(rel)
        if p.suffix.lower() == ".md":
            notes[rel] = p.read_text(encoding="utf-8", errors="replace")
            if p.name.lower() == "index.md":
                folders_with_index.add(rel.parent)
            if p.name.lower() not in SPECIAL:
                by_name[p.stem.lower()].append(str(rel))

    stems = defaultdict(list)
    for rel in notes:
        stems[rel.with_suffix("").as_posix().lower()].append(rel)
        stems[rel.stem.lower()].append(rel)

    def resolve(target, src):
        t = target.strip().replace("\\", "/")
        for c in (t.lower(), (src.parent / t).as_posix().lower()):
            if c in attachments:
                return attachments[c]
        t = t[:-3] if t.lower().endswith(".md") else t
        cands = [t.lower(), (src.parent / t).as_posix().lower()]
        for c in cands:
            if c in stems:
                return stems[c]
        return []

    broken, inbound = [], defaultdict(set)
    fm_missing, field_missing, bad_values, copied, stale = [], [], [], [], []
    unused_fields = []
    field_count = defaultdict(int)
    for text in notes.values():
        for k in frontmatter(text)[0] or {}:
            field_count[k] += 1
    queried = query_tokens(notes, scripts)

    def field_ok(k):
        if k in DENY_FIELDS:
            return False
        return (k in FIELDS or k.lower() in BUILTIN_FIELDS or k in ALLOW_FIELDS
                or k in queried or field_count[k] >= MIN_SHARED)
    for rel, text in notes.items():
        linktext = strip_code(text)
        for m in list(WIKILINK.finditer(linktext)) + list(MDLINK.finditer(linktext)):
            hits = resolve(m.group(1), rel)
            if not hits:
                broken.append(f"{rel} -> {m.group(1)}")
            for h in hits:
                if h != rel:
                    inbound[h].add(rel)
        if rel.name.lower() in {"log.md", "claude.md"} or rel == Path("index.md"):
            continue
        fm, body = frontmatter(text)
        if fm is None:
            fm_missing.append(str(rel))
            continue
        miss = [f for f in FIELDS if not fm.get(f)]
        if miss:
            field_missing.append(f"{rel}: missing {', '.join(miss)}")
        extra = [k for k in fm if not field_ok(k)]
        if extra:
            why = "denied" if any(k in DENY_FIELDS for k in extra) else "on this note only"
            unused_fields.append(f"{rel}: {', '.join(extra)} ({why}, not queried)")
        st = fm.get("status")
        if st and st not in STATUSES:
            bad_values.append(f"{rel}: status '{st}'")
        upd = None
        if fm.get("updated"):
            try:
                upd = dt.date.fromisoformat(fm["updated"])
            except ValueError:
                bad_values.append(f"{rel}: updated '{fm['updated']}' is not YYYY-MM-DD")
        if fm.get("description"):
            why = copied_looking(fm["description"], body)
            if why:
                copied.append(f"{rel}: {why}: \"{fm['description'][:70]}\"")
        if st == "active" and upd and (today - upd).days > stale_days:
            stale.append(f"{rel}: active, last updated {upd} ({(today - upd).days} days)")

    orphans = [str(r) for r in notes
               if r.name.lower() not in SPECIAL and not inbound.get(r)]
    notes_in = defaultdict(int)
    for r in notes:
        if r.name.lower() not in SPECIAL:
            notes_in[r.parent] += 1
    content_dirs = {d for d in all_dirs if notes_in[d] >= INDEX_MIN_NOTES}
    no_index = [str(d) for d in sorted(content_dirs) if d not in folders_with_index]
    dupes = [f"{n}: {', '.join(v)}" for n, v in sorted(by_name.items()) if len(v) > 1]

    return {
        "vault": str(vault), "today": str(today),
        "counted": {"md_files": len(notes),
                    "content_notes": sum(1 for r in notes if r.name.lower() not in SPECIAL)},
        "broken_links": broken, "orphans": orphans,
        "missing_frontmatter": fm_missing, "missing_fields": field_missing,
        "bad_values": bad_values, "unqueried_fields": unused_fields, "copied_descriptions": copied,
        "stale_active": stale, "duplicate_names": dupes,
        "folders_without_index": no_index,
        "code_in_vault": code_hits,
        "not_checked": [f"{CFG['review_dir']}/ (left for the owner)", "content contradictions between notes",
                        f"{CFG['raw_dir']}/ inbox"] + [f"outside the vault: {x}" for x in CFG["outside_vault"]],
    }


def snapshot(d):
    d = Path(d)
    return {p.relative_to(d).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(d.rglob("*")) if p.is_file()}


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("lint"); a.add_argument("vault"); a.add_argument("--today")
    a.add_argument("--stale-days", type=int); a.add_argument("--json", action="store_true")
    a.add_argument("--config")
    s = sub.add_parser("snapshot"); s.add_argument("dir"); s.add_argument("out")
    f = sub.add_parser("diff"); f.add_argument("before"); f.add_argument("after")
    b = sub.add_parser("backup"); b.add_argument("vault"); b.add_argument("zip")
    o = ap.parse_args()

    if o.cmd == "lint":
        cfg = load_config(o.config)
        today = dt.date.fromisoformat(o.today) if o.today else dt.date.today()
        r = lint(Path(o.vault), today, o.stale_days or cfg["stale_days"])
        if o.json:
            print(json.dumps(r, indent=2)); return
        print(f"Vault {r['vault']} on {r['today']}: {r['counted']['md_files']} .md files, "
              f"{r['counted']['content_notes']} content notes")
        total = 0
        for k, v in r.items():
            if isinstance(v, list) and k != "not_checked":
                total += len(v)
                print(f"\n{k} ({len(v)})")
                for x in v: print(f"  - {x}")
        print(f"\nfindings: {total}\nnot checked: " + "; ".join(r["not_checked"]))
    elif o.cmd == "snapshot":
        snap = snapshot(o.dir)
        Path(o.out).write_text(json.dumps(snap, indent=1))
        print(f"{len(snap)} files hashed")
    elif o.cmd == "diff":
        b0 = json.loads(Path(o.before).read_text()); a0 = json.loads(Path(o.after).read_text())
        added = sorted(set(a0) - set(b0)); removed = sorted(set(b0) - set(a0))
        changed = sorted(k for k in set(a0) & set(b0) if a0[k] != b0[k])
        print(f"before {len(b0)} files, after {len(a0)} files")
        for name, lst in (("added", added), ("changed", changed), ("removed", removed)):
            print(f"{name} ({len(lst)})"); [print(f"  - {x}") for x in lst]
    elif o.cmd == "backup":
        vault, zp = Path(o.vault), Path(o.zip)
        if zp.resolve().is_relative_to(vault.resolve()):
            sys.exit("backup zip must be outside the vault")
        if zp.exists():
            sys.exit(f"{zp} already exists; pick another name (e.g. add -2)")
        zp.parent.mkdir(parents=True, exist_ok=True)
        files = [p for p in vault.rglob("*") if p.is_file()]
        with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
            for p in files:
                z.write(p, p.relative_to(vault.parent).as_posix())
        with zipfile.ZipFile(zp) as z:
            n = sum(1 for i in z.infolist() if not i.is_dir()); bad = z.testzip()
        ok = n == len(files) and bad is None
        print(f"{'OK' if ok else 'MISMATCH'}: {len(files)} files in vault, {n} in zip, {zp}")
        sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
