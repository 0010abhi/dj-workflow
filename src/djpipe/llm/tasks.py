"""Concrete LLM tasks. Each is: a pydantic output schema + a prompt + a call to chat_json."""

from __future__ import annotations

from pydantic import BaseModel, Field

from djpipe.llm.client import OllamaClient


class ParsedTrackName(BaseModel):
    artist: str | None = Field(description="Primary artist(s), comma separated")
    title: str = Field(description="Track title without remix/mix suffix")
    mix: str | None = Field(
        default=None, description="Mix/remix descriptor, e.g. 'Artbat Remix', 'Extended Mix'"
    )
    is_indian: bool = Field(
        default=False, description="Hindi/Punjabi/Bollywood/Indian-classical source material"
    )


_SYSTEM = (
    "You clean messy DJ music filenames into structured metadata. "
    "Drop website names, bitrate labels, track numbers and 'free download' noise. "
    "Never invent artists that are not in the text. Answer only with JSON."
)


def parse_track_name(client: OllamaClient, raw_name: str, hints: str = "") -> ParsedTrackName:
    user = f"Filename: {raw_name!r}"
    if hints:
        user += f"\nExisting tags: {hints}"
    return client.chat_json(_SYSTEM, user, ParsedTrackName)


def display_title(p: ParsedTrackName) -> str:
    return f"{p.title} ({p.mix})" if p.mix else p.title
