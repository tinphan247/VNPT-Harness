"""AsyncOpenAI client wrapper for VNPT AI Track 2 gateway with quota, deadline, and error handling."""
from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass
from typing import Any

import openai
from openai import AsyncOpenAI


def resolve_models(raw_models: str | None = None, fallback_model: str | None = None) -> dict[str, str]:
    """Map logical roles ('v-flash', 'v-swift', 'v-pro') by suffix from VNPTAI_MODELS."""
    raw = raw_models or os.environ.get("VNPTAI_MODELS", "")
    names = [m.strip() for m in raw.split(",") if m.strip()]
    mapping: dict[str, str] = {}
    for name in names:
        suffix = name.split("/")[-1].strip()
        mapping[suffix] = name
    if fallback_model:
        suffix = fallback_model.split("/")[-1].strip()
        mapping.setdefault(suffix, fallback_model)
    return mapping


@dataclass
class LLMResult:
    model: str
    response_id: str | None
    content: str | None
    reasoning_content: str | None
    tool_calls: list[dict[str, Any]]
    finish_reason: str | None
    prompt_tokens: int
    completion_tokens: int
    cached_tokens: int


class GatewayLLMClient:
    """Manages AsyncOpenAI calls against the VNPT gateway within a monotonic task deadline."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        models: dict[str, str],
        deadline_monotonic: float,
        reserve_sec: float = 30.0,
    ) -> None:
        self.base_url = base_url
        self.api_key = api_key
        self.models = models
        self.deadline = deadline_monotonic
        self.reserve_sec = reserve_sec
        self.client = AsyncOpenAI(
            base_url=base_url,
            api_key=api_key,
            timeout=90.0,
            max_retries=0,  # Harness coordinates retries explicitly within task budget
        )

    def pick_model(self, role: str) -> str:
        """Pick exact gateway model name for role ('v-flash', 'v-swift', 'v-pro')."""
        if role in self.models:
            return self.models[role]
        for fallback in ("v-swift", "v-flash", "v-pro"):
            if fallback in self.models:
                return self.models[fallback]
        return next(iter(self.models.values()))

    def remaining_sec(self) -> float:
        return self.deadline - time.monotonic()

    def usable_remaining_sec(self) -> float:
        return (self.deadline - self.reserve_sec) - time.monotonic()

    async def chat(
        self,
        *,
        role: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        tool_choice: str | dict[str, Any] | None = None,
        max_tokens: int = 4096,
        temperature: float = 0.0,
        enable_thinking: bool = False,
        reasoning_effort: str | None = None,
        parallel_tool_calls: bool = True,
    ) -> LLMResult:
        model = self.pick_model(role)
        current_max_tokens = max_tokens
        current_thinking = enable_thinking
        current_effort = reasoning_effort

        # Up to 3 attempts within usable deadline
        for attempt in range(3):
            rem = self.usable_remaining_sec()
            if rem <= 5.0:
                raise TimeoutError("Task deadline approaching; stopping LLM call")

            req_timeout = min(85.0, max(10.0, rem - 2.0))
            kwargs: dict[str, Any] = {
                "model": model,
                "messages": messages,
                "max_tokens": current_max_tokens,
                "temperature": temperature,
                "stream": False,
                "timeout": req_timeout,
            }
            if tools:
                kwargs["tools"] = tools
                if tool_choice is not None:
                    kwargs["tool_choice"] = tool_choice
                kwargs["parallel_tool_calls"] = parallel_tool_calls

            is_pro = model.endswith("v-pro")
            if is_pro:
                if current_effort in ("low", "medium", "xhigh"):
                    kwargs["reasoning_effort"] = current_effort
                    kwargs["max_tokens"] = max(current_max_tokens, 8192)
                    if temperature == 0.0:
                        kwargs["temperature"] = 1.0
                        kwargs["top_p"] = 0.95
            else:
                if current_thinking:
                    kwargs["extra_body"] = {"chat_template_kwargs": {"enable_thinking": True}}
                    kwargs["max_tokens"] = max(current_max_tokens, 8192)
                    if temperature == 0.0:
                        kwargs["temperature"] = 1.0
                        kwargs["top_p"] = 0.95

            try:
                resp = await self.client.chat.completions.create(**kwargs)
                choice = resp.choices[0]
                msg = choice.message

                # Handle thinking exhausting max_tokens (content None & no tool_calls)
                if (
                    choice.finish_reason == "length"
                    and not msg.content
                    and not getattr(msg, "tool_calls", None)
                    and attempt < 2
                ):
                    current_thinking = False
                    current_effort = None
                    current_max_tokens = min(8192, current_max_tokens * 2)
                    continue

                parsed_calls: list[dict[str, Any]] = []
                for tc in getattr(msg, "tool_calls", None) or []:
                    raw_args = tc.function.arguments or "{}"
                    try:
                        args_obj = json.loads(raw_args)
                        if not isinstance(args_obj, dict):
                            args_obj = {"_raw": raw_args, "_error": "arguments must be a JSON object"}
                    except json.JSONDecodeError as je:
                        args_obj = {"_raw": raw_args, "_error": f"Invalid JSON arguments: {je}"}
                    parsed_calls.append(
                        {
                            "id": tc.id,
                            "name": tc.function.name,
                            "arguments": args_obj,
                            "raw_arguments": raw_args,
                        }
                    )

                usage = resp.usage
                p_tok = getattr(usage, "prompt_tokens", 0) or 0
                c_tok = getattr(usage, "completion_tokens", 0) or 0
                cached = 0
                details = getattr(usage, "prompt_tokens_details", None)
                if details is not None:
                    cached = getattr(details, "cached_tokens", 0) or 0

                return LLMResult(
                    model=model,
                    response_id=getattr(resp, "id", None),
                    content=msg.content,
                    reasoning_content=getattr(msg, "reasoning_content", None),
                    tool_calls=parsed_calls,
                    finish_reason=choice.finish_reason,
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    cached_tokens=cached,
                )

            except openai.RateLimitError:
                if attempt >= 2:
                    raise
                # Wait until next minute boundary (+1.5s) if enough budget remains
                wait_sec = (60.0 - (time.time() % 60.0)) + 1.5
                wait_sec = min(wait_sec, 62.0)
                if self.usable_remaining_sec() - wait_sec < 12.0:
                    raise
                await asyncio.sleep(wait_sec)

            except (openai.APIConnectionError, openai.APITimeoutError):
                if attempt >= 2:
                    raise
                if self.usable_remaining_sec() < 15.0:
                    raise
                await asyncio.sleep(2.0 * (attempt + 1))

            except openai.InternalServerError as ise:
                if attempt >= 2:
                    raise
                msg_str = str(ise).lower()
                # Fallback to another model if current model errors repeatedly
                if "parameter" in msg_str or "invalid" in msg_str:
                    current_thinking = False
                    current_effort = None
                elif attempt == 1:
                    model = self.pick_model("v-swift" if not model.endswith("v-swift") else "v-flash")
                if self.usable_remaining_sec() < 12.0:
                    raise
                await asyncio.sleep(2.0)

            except openai.BadRequestError:
                # Context length or bad parameter: disable thinking and let caller compact
                if current_thinking or current_effort:
                    current_thinking = False
                    current_effort = None
                    continue
                raise

        raise RuntimeError("Exhausted LLM chat attempts")
