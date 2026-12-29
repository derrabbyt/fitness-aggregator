"""The model's Markdown as Telegram HTML (parse_mode="HTML").

Telegram has bold, italic, underline, strikethrough, code, pre, links and
blockquotes, but no headings, lists or tables. So: headings become bold
lines, "- " / "* " items get a bullet, tables become a monospace block,
horizontal rules are dropped; everything else is escaped. Unknown or broken
Markdown just stays as text.
"""

import html
import re

_FENCE = re.compile(r"^\s*```")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*\s*$")
_BULLET = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_QUOTE = re.compile(r"^\s*>\s?(.*)$")
_RULE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")
_TABLE = re.compile(r"^\s*\|.*\|\s*$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")

_INLINE = [
    (re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*"), r"<b>\1</b>"),
    (re.compile(r"__(?=\S)(.+?)(?<=\S)__"), r"<b>\1</b>"),
    (re.compile(r"(?<![\w*])\*(?=\S)(.+?)(?<=\S)\*(?![\w*])"), r"<i>\1</i>"),
    (re.compile(r"(?<![\w_])_(?=\S)(.+?)(?<=\S)_(?![\w_])"), r"<i>\1</i>"),
    (re.compile(r"~~(?=\S)(.+?)(?<=\S)~~"), r"<s>\1</s>"),
]
_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_CODE = re.compile(r"`([^`]+)`")


def to_html(text: str) -> str:
    out: list[str] = []
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        if _FENCE.match(line):  # ``` block ``` -> <pre>
            body = []
            i += 1
            while i < len(lines) and not _FENCE.match(lines[i]):
                body.append(lines[i])
                i += 1
            out.append(f"<pre>{html.escape(chr(10).join(body))}</pre>")
            i += 1
            continue
        if _TABLE.match(line):  # | a | b | rows -> aligned monospace
            rows = []
            while i < len(lines) and _TABLE.match(lines[i]):
                if not _TABLE_SEP.match(lines[i]):
                    rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            out.append(f"<pre>{html.escape(_table(rows))}</pre>")
            continue
        out.append(_line(line))
        i += 1
    return "\n".join(out).strip()


def _line(line: str) -> str:
    if _RULE.match(line):
        return ""
    if m := _HEADING.match(line):
        return f"<b>{_inline(m.group(1))}</b>"
    if m := _BULLET.match(line):
        return f"{m.group(1)}• {_inline(m.group(2))}"
    if m := _QUOTE.match(line):
        return f"<blockquote>{_inline(m.group(1))}</blockquote>"
    return _inline(line)


def _inline(text: str) -> str:
    """Escape, then code spans (kept verbatim), links and emphasis."""
    parts = _CODE.split(text)  # odd indexes are code spans
    out = []
    for n, part in enumerate(parts):
        if n % 2:
            out.append(f"<code>{html.escape(part)}</code>")
            continue
        links: list[str] = []

        def keep(m: re.Match) -> str:
            links.append(f'<a href="{html.escape(m.group(2), quote=True)}">{html.escape(m.group(1))}</a>')
            return f"\x00{len(links) - 1}\x00"

        s = html.escape(_LINK.sub(keep, part), quote=False)
        for pattern, repl in _INLINE:
            s = pattern.sub(repl, s)
        out.append(re.sub(r"\x00(\d+)\x00", lambda m: links[int(m.group(1))], s))
    return "".join(out)


def _table(rows: list[list[str]]) -> str:
    rows = [[re.sub(r"\*\*|__|`", "", c) for c in r] for r in rows]
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    widths = [max(len(r[c]) for r in rows) for c in range(width)]
    return "\n".join("  ".join(r[c].ljust(widths[c]) for c in range(width)).rstrip() for r in rows)
