"""Downloadable repository handbook built only from the parsed repository model.

No language model and no canned descriptions. Every statement is either read
from the model (names, files, lines, relationships) or quoted from the README.
When the parser found nothing, the handbook says so instead of guessing.
"""
from __future__ import annotations

import io
import re
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

_MEMBER_KINDS = {"method", "constructor", "field", "property"}
_ID = re.compile(r"^[a-z]{2,10}_(.+)_(\d+)$")


def _short(raw: Any) -> str:
    s = str(raw or "")
    m = _ID.match(s)
    if m:
        s = m.group(1)
    return s.split("::")[-1].split(".")[-1]


def _is_member(c: Dict[str, Any]) -> bool:
    kind = str(c.get("kind") or "").lower()
    if kind in _MEMBER_KINDS:
        return True
    return kind == "function" and bool((c.get("metadata") or {}).get("parent_class"))


def _lines(c: Dict[str, Any]) -> str:
    start, end = c.get("line_start"), c.get("line_end")
    if not start:
        return ""
    return f"#L{start}-L{end}" if end else f"#L{start}"


def _where(c: Dict[str, Any]) -> str:
    return f"`{c.get('file') or 'unknown file'}{_lines(c)}`"


class _Index:
    def __init__(self, model: Dict[str, Any]):
        entries = model.get("classes") or []
        self.types = [c for c in entries if not _is_member(c) and c.get("name")]
        self.members = [c for c in entries if _is_member(c) and c.get("name")]

        by_name: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for c in self.types:
            by_name[c["name"]].append(c)
        self.unique = {n: v[0] for n, v in by_name.items() if len(v) == 1}
        self.duplicates = sorted(n for n, v in by_name.items() if len(v) > 1)

        owners: Dict[str, Set[str]] = defaultdict(set)
        self.members_of: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
        for m in self.members:
            parent = _short((m.get("metadata") or {}).get("parent_class"))
            if not parent:
                parts = str(m.get("qualified_name") or "").split(".")
                parent = parts[-2] if len(parts) > 1 else ""
            if parent:
                self.members_of[(m.get("file") or "", parent)].append(m)
                owners[m["name"]].add(parent)
        self.member_owner = {n: next(iter(p)) for n, p in owners.items() if len(p) == 1}

        self.uses: Dict[str, Set[Tuple[str, str]]] = defaultdict(set)
        self.used_by: Dict[str, Set[Tuple[str, str]]] = defaultdict(set)
        self.unresolved = 0
        for r in model.get("relationships") or []:
            src, dst = self.resolve(r.get("source")), self.resolve(r.get("target"))
            if not src or not dst:
                self.unresolved += 1
                continue
            if src != dst:
                rel = str(r.get("type") or "related").upper()
                self.uses[src].add((rel, dst))
                self.used_by[dst].add((rel, src))

    def resolve(self, raw: Any) -> Optional[str]:
        """Map a relationship end to one unambiguous type name, else None."""
        name = _short(raw)
        if name in self.unique:
            return name
        owner = self.member_owner.get(name)
        if owner is None and "_" in name:
            owner = name.split("_", 1)[0]
        return owner if owner in self.unique else None


def _readme_intro(model: Dict[str, Any]) -> str:
    root = model.get("repo_path")
    if not root:
        return ""
    base = Path(root).resolve()
    for name in ("README.md", "README.rst", "README.txt", "README"):
        path = base / name
        # A README symlinked outside the repository must not be exported.
        if path.is_file() and base in path.resolve().parents:
            text = path.read_text(encoding="utf-8", errors="replace")[:20000]
            for block in re.split(r"\n\s*\n", text):
                block = block.strip()
                if block[:1] in "#![<|`=-" or "](" in block.split("\n")[0][:40]:
                    continue
                # Skip paragraphs that are mostly links; keep real prose.
                prose = re.sub(r"\[[^\]]*\](\([^)]*\)|\[[^\]]*\])|https?://\S+", "", block)
                if len(prose.strip()) > 80:
                    return block[:1200]
    return ""


def _module_of(path: str) -> str:
    parent = str(Path((path or "").replace("\\", "/")).parent).replace("\\", "/")
    return "(root)" if parent in (".", "") else parent


def _overview(model: Dict[str, Any], ix: _Index) -> str:
    stats = model.get("stats") or {}
    summary = model.get("repo_summary") or {}
    out = [f"# 1. Overview of {model.get('repo') or 'repository'}", ""]
    intro = _readme_intro(model)
    if intro:
        out += ["What the project's README says (quoted, not checked against the code):", ""]
        out += [f"> {line}" for line in intro.splitlines()] + [""]
    out += [
        "## What the parser found",
        f"- Main language: {summary.get('language') or 'unknown'}",
        f"- Build system: {summary.get('build_system') or 'not detected'}",
        f"- Files parsed: {stats.get('files_parsed', 'unknown')}, failed: {stats.get('files_failed', 0)}",
        f"- Types and top-level functions: {len(ix.types)}",
        f"- HTTP endpoints: {len(model.get('endpoints') or [])}",
    ]
    return "\n".join(out) + "\n"


def _reading_order(ix: _Index) -> str:
    ranked = sorted(ix.unique, key=lambda n: (-len({u for _, u in ix.used_by[n]}), n))
    ranked = [n for n in ranked if ix.used_by[n] and not ix.unique[n].get("is_test")]
    out = ["# 2. Reading order", "",
           "Start with what the most other code relies on.", ""]
    if not ranked:
        out.append("The parser found no relationships, so no order can be suggested.")
    for i, name in enumerate(ranked[:15], 1):
        users = sorted({u for _, u in ix.used_by[name]})
        out.append(f"{i}. **{name}**, {_where(ix.unique[name])}. Used by {len(users)}: "
                   + ", ".join(f"`{u}`" for u in users[:6]) + (" and more" if len(users) > 6 else ""))
    return "\n".join(out) + "\n"


def _traces(model: Dict[str, Any], ix: _Index) -> str:
    out = ["# 3. Following a request", "",
           "Each trace starts at an endpoint and follows relationships between types.",
           "It shows what is connected in the code, not the exact order at run time.", ""]
    endpoints = model.get("endpoints") or []
    if not endpoints:
        return "\n".join(out + ["No HTTP endpoints were detected."]) + "\n"
    for ep in endpoints:
        out.append(f"## {ep.get('method') or ''} {ep.get('route') or '(unknown route)'}".rstrip())
        out.append(f"Declared in `{ep.get('file') or 'unknown file'}`")
        start = ix.resolve(ep.get("handler"))
        if not start:
            out += ["The handler could not be matched to one type.", ""]
            continue
        seen = {start}

        def walk(name: str, depth: int) -> None:
            targets: Dict[str, List[str]] = defaultdict(list)
            for rel, dst in sorted(ix.uses.get(name, ())):
                targets[dst].append(rel)
            for dst, rels in sorted(targets.items()):
                repeat = dst in seen
                out.append(f"{'  ' * depth}- {', '.join(rels)} `{dst}`" + (" (shown above)" if repeat else ""))
                if not repeat and depth < 2:
                    seen.add(dst)
                    walk(dst, depth + 1)

        out.append(f"Handled in `{start}`:")
        walk(start, 0)
        if len(seen) == 1 and not ix.uses.get(start):
            out.append("- No outgoing relationship was found.")
        out.append("")
    return "\n".join(out) + "\n"


def _links(edges: Set[Tuple[str, str]]) -> str:
    if not edges:
        return "none found by the parser (this does not prove there are none)"
    return ", ".join(f"`{name}` ({rel})" for rel, name in sorted(edges, key=lambda e: (e[1], e[0])))


def _module_page(module: str, types: List[Dict[str, Any]], ix: _Index) -> str:
    out = [f"# Folder: {module}", ""]
    for c in sorted(types, key=lambda c: (c.get("file") or "", c.get("line_start") or 0)):
        name = c["name"]
        out += [f"## {name}",
                f"{c.get('kind') or 'type'} at {_where(c)}"]
        if c.get("signature"):
            out += ["", "```", str(c["signature"]), "```"]
        if c.get("annotations"):
            out.append("- Annotations: " + ", ".join(f"`{a}`" for a in c["annotations"]))
        if name in ix.unique:
            out.append(f"- Uses: {_links(ix.uses.get(name, set()))}")
            out.append(f"- Used by: {_links(ix.used_by.get(name, set()))}")
        else:
            out.append("- Several types share this name, so relationships are not assigned.")
        members = ix.members_of.get((c.get("file") or "", name), [])
        if members:
            out.append("- Members:")
            for m in sorted(members, key=lambda m: m.get("line_start") or 0):
                lines = _lines(m)
                out.append(f"  - `{m.get('signature') or m['name']}`" + (f" {lines[1:]}" if lines else ""))
        out.append("")
    return "\n".join(out) + "\n"


def _self_check(ix: _Index) -> str:
    ranked = sorted((n for n in ix.unique if ix.used_by.get(n)),
                    key=lambda n: (-len(ix.used_by[n]), n))
    out = ["# 4. Check your understanding", "",
           "Answer from memory first, then open the answer.", ""]
    if not ranked:
        out.append("Not enough relationships were found to build questions.")
    for i, name in enumerate(ranked[:10], 1):
        answer = ", ".join(f"`{u}`" for u in sorted({u for _, u in ix.used_by[name]}))
        out += [f"**{i}. Which code uses `{name}`, and what could break if you change it?**", "",
                f"<details><summary>Answer</summary>\n\nThe parser found: {answer}\n\n</details>", ""]
    return "\n".join(out) + "\n"


def _gaps(model: Dict[str, Any], ix: _Index) -> str:
    out = ["# What this handbook does not know", "",
           f"- Relationships that could not be matched to one type: {ix.unresolved}",
           f"- Names shared by several types: {', '.join(ix.duplicates) or 'none'}",
           "- Behaviour that only appears at run time (configuration, reflection, dynamic calls) is not covered.",
           "- Files in unsupported languages are not covered.",
           "- A type used only inside a method body or signature may be missing from Uses."]
    errors = model.get("parse_errors") or []
    out.append(f"- Files that failed to parse: {len(errors)}")
    out += [f"  - `{e.get('file')}`" for e in errors]
    return "\n".join(out) + "\n"


def build_handbook(model: Dict[str, Any]) -> Dict[str, str]:
    """Return {relative path: markdown} covering every parsed type."""
    ix = _Index(model)
    pages = {
        "01-overview.md": _overview(model, ix),
        "02-reading-order.md": _reading_order(ix),
        "03-request-traces.md": _traces(model, ix),
        "04-self-check.md": _self_check(ix),
        "05-gaps.md": _gaps(model, ix),
    }
    modules: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for c in ix.types:
        modules[_module_of(c.get("file") or "")].append(c)

    index = ["# Repository handbook", "", "Read in order:", ""]
    index += [f"- [{p[3:-3].replace('-', ' ').capitalize()}]({p})" for p in sorted(pages)]
    index += ["", "## Every folder", ""]
    for number, module in enumerate(sorted(modules), 1):
        slug = re.sub(r"[^A-Za-z0-9]+", "-", module).strip("-")[-60:] or "root"
        path = f"folders/{number:03d}-{slug}.md"
        pages[path] = _module_page(module, modules[module], ix)
        index.append(f"- [{module}]({path}) ({len(modules[module])})")
    pages["README.md"] = "\n".join(index) + "\n"
    return pages


def handbook_zip(model: Dict[str, Any]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path, text in sorted(build_handbook(model).items()):
            zf.writestr(path, text)
    return buf.getvalue()
