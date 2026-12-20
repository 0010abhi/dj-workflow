"""Knowledge base: markdown articles shipped with the package (djpipe/kb/*.md).

Front matter (between --- lines): title, summary, order, icon, and optional `issues`
(quality issue codes the article explains, so the app can link "why?" to it). The same
articles are meant for the agent layer to read, so humans and agents share one source.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib import resources


@dataclass
class Article:
    slug: str
    title: str
    summary: str = ""
    order: int = 99
    icon: str = "📄"
    issues: list[str] = field(default_factory=list)
    body: str = ""


def _parse(slug: str, text: str) -> Article:
    meta: dict[str, str] = {}
    body = text
    if text.startswith("---"):
        head, _, body = text[3:].partition("\n---")
        for line in head.strip().splitlines():
            k, _, v = line.partition(":")
            meta[k.strip()] = v.strip()
    return Article(
        slug=slug,
        title=meta.get("title", slug.replace("-", " ").title()),
        summary=meta.get("summary", ""),
        order=int(meta.get("order", 99)),
        icon=meta.get("icon", "📄"),
        issues=[c.strip() for c in meta.get("issues", "").split(",") if c.strip()],
        body=body.lstrip("\n"),
    )


def articles() -> list[Article]:
    root = resources.files("djpipe") / "kb"
    out = [
        _parse(f.name.removesuffix(".md"), f.read_text(encoding="utf-8"))
        for f in root.iterdir()
        if f.name.endswith(".md")
    ]
    return sorted(out, key=lambda a: (a.order, a.title))


def article(slug: str) -> Article | None:
    return next((a for a in articles() if a.slug == slug), None)
