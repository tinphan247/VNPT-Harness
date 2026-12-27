"""AsyncOpenAI client wrapper for VNPT AI Track 2 gateway with quota, deadline, and error handling."""
from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import openai
from openai import AsyncOpenAI

from .quota import GatewayQuota, estimate_request_tokens
from .trajectory_writer import TrajectoryRecorder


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
    content: str | None
    tool_calls: list[dict[str, Any]]
    step_id: int


def retry_after_seconds(error: openai.RateLimitError) -> float:
    headers = error.response.headers
    milliseconds = headers.get("retry-after-ms")
    retry_after = headers.get("retry-after")
    try:
        if milliseconds:
            return max(0.0, float(milliseconds) / 1000)
        if retry_after:
            try:
                return max(0.0, float(retry_after))
            except ValueError:
                date = parsedate_to_datetime(retry_after)
                return max(0.0, (date - datetime.now(timezone.utc)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        pass
    return 60 - (time.time() % 60) + 1.5


class GatewayLLMClient:
    """Manages AsyncOpenAI calls against the VNPT gateway within a monotonic task deadline."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        models: dict[str, str],
        deadline_monotonic: float,
        reserve_sec: float,
        quota: GatewayQuota,
        recorder: TrajectoryRecorder,
    ) -> None:
        self.models = models
        self.deadline = deadline_monotonic
        self.reserve_sec = reserve_sec
        self.quota = quota
        self.recorder = recorder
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
        estimated_input = estimate_request_tokens(messages, tools)
        last_rate_limit: openai.RateLimitError | None = None

        for attempt in range(3):
            kwargs: dict[str, Any] = {
                "model": model,
                "messages": messages,
                "max_tokens": current_max_tokens,
                "temperature": temperature,
                "stream": False,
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

            cutoff = self.deadline - self.reserve_sec
            try:
                reservation = await self.quota.reserve(estimated_input + kwargs["max_tokens"], cutoff - 1)
            except TimeoutError:
                if last_rate_limit is not None:
                    raise last_rate_limit
                raise
            req_timeout = min(85.0, self.usable_remaining_sec())
            try:
                async with asyncio.timeout(req_timeout):
                    resp = await self.client.chat.completions.create(**kwargs, timeout=req_timeout)
                last_rate_limit = None
                usage = resp.usage
                prompt_tokens = getattr(usage, "prompt_tokens", 0) or 0
                completion_tokens = getattr(usage, "completion_tokens", 0) or 0
                details = getattr(usage, "prompt_tokens_details", None)
                reservation.tokens = getattr(usage, "total_tokens", None) or prompt_tokens + completion_tokens
                choice = resp.choices[0] if resp.choices else None
                msg = choice.message if choice is not None else None
                content = getattr(msg, "content", None)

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

                step_id = self.recorder.add_agent_step(
                    model_name=model,
                    response_id=getattr(resp, "id", None),
                    message=content or "",
                    reasoning_content=getattr(msg, "reasoning_content", None),
                    reasoning_effort=kwargs.get("reasoning_effort"),
                    tool_calls=parsed_calls,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    cached_tokens=getattr(details, "cached_tokens", 0) or 0,
                )
                if (
                    getattr(choice, "finish_reason", None) == "length"
                    and not content
                    and not parsed_calls
                    and attempt < 2
                ):
                    current_thinking = False
                    current_effort = None
                    current_max_tokens = min(8192, current_max_tokens * 2)
                    continue
                return LLMResult(content, parsed_calls, step_id)

            except openai.RateLimitError as error:
                reservation.tokens = 0
                last_rate_limit = error
                self.quota.defer(retry_after_seconds(error))
                if attempt >= 2:
                    raise

            except (openai.APIConnectionError, TimeoutError):
                reservation.tokens = 0
                if attempt >= 2:
                    raise
                if self.usable_remaining_sec() < 15.0:
                    raise
                await asyncio.sleep(2.0 * (attempt + 1))

            except openai.InternalServerError as ise:
                reservation.tokens = 0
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
                reservation.tokens = 0
                # Context length or bad parameter: disable thinking and let caller compact
                if current_thinking or current_effort:
                    current_thinking = False
                    current_effort = None
                    continue
                raise

        raise RuntimeError("Exhausted LLM chat attempts")
