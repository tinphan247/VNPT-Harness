"""Coordinate requests and estimated token usage before calling the gateway."""
from __future__ import annotations

import asyncio
import base64
import binascii
import json
import math
import time
from collections import deque
from dataclasses import dataclass
from typing import Any
from weakref import WeakKeyDictionary


@dataclass
class Reservation:
    started: float
    tokens: int


class GatewayQuota:
    def __init__(self, requests_per_minute: int, tokens_per_minute: int) -> None:
        self.requests_per_minute = requests_per_minute
        self.tokens_per_minute = tokens_per_minute
        self.requests: deque[Reservation] = deque()
        self.cooldown_until = 0.0

    def defer(self, seconds: float) -> None:
        self.cooldown_until = max(self.cooldown_until, time.monotonic() + seconds)

    async def reserve(self, estimated_tokens: int, cutoff: float) -> Reservation:
        # Allow a conservative overestimate to use one full window.
        tokens = min(estimated_tokens, self.tokens_per_minute)
        while True:
            now = time.monotonic()
            if now >= cutoff:
                raise TimeoutError("No time left for a gateway request")
            while self.requests and self.requests[0].started <= now - 60:
                self.requests.popleft()
            wait_until = self.cooldown_until
            if (
                len(self.requests) >= self.requests_per_minute
                or sum(req.tokens for req in self.requests) + tokens > self.tokens_per_minute
            ):
                wait_until = max(wait_until, self.requests[0].started + 60)
            if wait_until <= now:
                request = Reservation(now, tokens)
                self.requests.append(request)
                return request
            if wait_until >= cutoff:
                raise TimeoutError("Gateway quota will not be available before the deadline")
            await asyncio.sleep(wait_until - now)


_public_quotas: WeakKeyDictionary[
    asyncio.AbstractEventLoop, dict[tuple[str, str], GatewayQuota]
] = WeakKeyDictionary()


def gateway_quota(round_number: str, base_url: str, api_key: str) -> GatewayQuota:
    """Public trials share the team quota. Private tasks have individual quotas."""
    if round_number == "2":
        return GatewayQuota(30, 300_000)
    quotas = _public_quotas.setdefault(asyncio.get_running_loop(), {})
    return quotas.setdefault((base_url, api_key), GatewayQuota(20, 200_000))


def _estimate_image_tokens(url: str) -> int:
    if url.startswith("data:image/png;base64,"):
        try:
            header = base64.b64decode(url.split(",", 1)[1][:32], validate=True)
            if header.startswith(b"\x89PNG\r\n\x1a\n") and len(header) == 24:
                width = int.from_bytes(header[16:20], "big")
                height = int.from_bytes(header[20:24], "big")
                return math.ceil(width * height / 1024)
        except binascii.Error:
            pass
    return 4096


def estimate_request_tokens(messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None) -> int:
    """Reserve conservatively for text and estimate images from pixel dimensions."""
    text_messages = []
    image_tokens = 0
    for message in messages:
        content = message.get("content")
        if not isinstance(content, list):
            text_messages.append(message)
            continue
        text_parts = []
        for part in content:
            if part.get("type") == "image_url":
                image_tokens += _estimate_image_tokens(part["image_url"]["url"])
            else:
                text_parts.append(part)
        text_messages.append({**message, "content": text_parts})
    text_bytes = len(json.dumps([text_messages, tools], ensure_ascii=False).encode("utf-8"))
    return text_bytes + image_tokens
