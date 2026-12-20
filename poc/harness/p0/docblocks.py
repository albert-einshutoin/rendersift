"""Generated regions in the markdown reports.

A doc marks a generated region with `<!-- PREFIX:NAME -->` ... `<!-- /PREFIX:NAME -->`. Two forms:
  block   the opening marker ends its line; the generator returns a list of lines
  inline  the region sits inside a sentence or table cell; the generator returns one string
A name may appear more than once (every copy gets the same text), but a generator that quotes a figure in
several places should give each place its own name: then deleting one copy is reported as a missing block. A marker quoted in inline code
(`` `<!-- p0:NAME -->` `` in prose that explains the convention) is not a marker. Text outside the markers is
never read or changed, so prose is not parsed; only what is between markers is checked by
`python -m report_sync`.

A marker that starts a Markdown line (after indentation, list or quote markers) must be alone on that line.
GitHub treats a line that starts with `<!--` as an HTML block, so any text after the marker on that line would be
shown as raw HTML: links, emphasis and code stop rendering, and some renderers drop the text. `fill` rejects it.
"""
from __future__ import annotations

import re
from collections.abc import Callable

Block = Callable[[], "list[str] | str"]


def _markers(text: str, prefix: str) -> list[re.Match]:
    """Every <!-- PREFIX:NAME --> and <!-- /PREFIX:NAME --> in order, except ones quoted as `inline code`."""
    found = re.finditer(rf"<!-- (/?){re.escape(prefix)}:([\w-]+) -->", text)
    return [m for m in found if not (text[m.start() - 1:m.start()] == "`" and text[m.end():m.end() + 1] == "`")]


# What may come before a block-level `<!--` on its line: indentation, list item and block quote markers.
_LINE_START = re.compile(r"(?:[ \t]*(?:[-*+]|\d{1,9}[.)])[ \t]+|[ \t]*>[ \t]?)*[ \t]*")


def _swallows(text: str, m: re.Match) -> bool:
    """True if marker `m` starts a Markdown line and has text after it on that line."""
    start = text.rfind("\n", 0, m.start()) + 1
    end = text.find("\n", m.end())
    rest = text[m.end():] if end < 0 else text[m.end():end]
    return bool(_LINE_START.fullmatch(text[start:m.start()])) and rest.strip() != ""


def fill(text: str, prefix: str, blocks: dict[str, Block], where: str) -> str:
    """Return `text` with every PREFIX region regenerated. Unknown, missing, unclosed or nested markers are errors."""
    marks = _markers(text, prefix)
    names = {m.group(2) for m in marks}
    if unknown := sorted(names - set(blocks)):
        raise ValueError(f"{where}: unknown {prefix} marker(s): {', '.join(unknown)}")
    if missing := sorted(set(blocks) - names):
        raise ValueError(f"{where}: missing {prefix} block(s): {', '.join(missing)}")
    for m in marks:
        if _swallows(text, m):
            line = text.count("\n", 0, m.start()) + 1
            raise ValueError(f"{where}:{line}: {prefix}:{m.group(2)} marker starts a line with text after it; GitHub "
                             "renders that line as raw HTML. Put the marker on its own line or after other text")
    values: dict[str, list[str] | str] = {}
    out, pos = [], 0
    for open_, close in zip(marks[::2], marks[1::2]):
        name = open_.group(2)
        if open_.group(1) or close.group(1) != "/" or close.group(2) != name:
            raise ValueError(f"{where}: {prefix}:{name} opened at offset {open_.start()} is not closed by its own marker")
        if name not in values:
            values[name] = blocks[name]()
        value = values[name]
        if isinstance(value, str):
            if "\n" in value:
                raise ValueError(f"{where}: inline block {prefix}:{name} produced a line break")
            body = value
        else:
            body = "\n" + "\n".join(value) + "\n"
        out += [text[pos:open_.end()], body]
        pos = close.start()
    if len(marks) % 2:
        raise ValueError(f"{where}: unclosed {prefix}:{marks[-1].group(2)} marker")
    return "".join(out) + text[pos:]
