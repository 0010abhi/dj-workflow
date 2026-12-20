from __future__ import annotations

import json
import os

import httpx
import pytest

from djpipe.core.config import LLMConfig
from djpipe.llm.client import LLMError, OllamaClient
from djpipe.llm.tasks import ParsedTrackName, parse_track_name


def _client(replies: list[str]) -> tuple[OllamaClient, list[dict]]:
    seen: list[dict] = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        seen.append(body)
        return httpx.Response(200, json={"message": {"content": replies[len(seen) - 1]}})

    return OllamaClient(LLMConfig(), transport=httpx.MockTransport(handler)), seen


def test_schema_is_sent_as_format():
    c, seen = _client(['{"artist": "Artbat", "title": "Horizon", "mix": null}'])
    out = parse_track_name(c, "artbat-horizon")
    assert out.artist == "Artbat"
    assert seen[0]["format"]["properties"].keys() >= {"artist", "title"}


def test_self_corrects_after_invalid_json():
    c, seen = _client(['{"artist": "X"}', '{"artist": "X", "title": "Y"}'])
    out = parse_track_name(c, "x - y")
    assert out.title == "Y"
    assert "invalid" in seen[1]["messages"][-1]["content"]


def test_gives_up_after_retries():
    c, _ = _client(["{}"] * 3)
    with pytest.raises(LLMError):
        c.chat_json("s", "u", ParsedTrackName, retries=2)


@pytest.mark.ollama
@pytest.mark.skipif(not os.environ.get("DJPIPE_TEST_OLLAMA"), reason="set DJPIPE_TEST_OLLAMA=1")
def test_live_model():
    with OllamaClient(LLMConfig()) as c:
        out = parse_track_name(c, "05_Anyma_-_Welcome_To_The_Opera_(Extended_Mix)_[320kbps]")
    assert "anyma" in (out.artist or "").lower()
