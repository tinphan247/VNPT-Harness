"""Atomic ATIF-v1.8 trajectory writer and secret redactor."""
from __future__ import annotations

import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from harbor.models.agent.context import AgentContext, ModelUsage
from harbor.models.trajectories import (
    Agent,
    FinalMetrics,
    Metrics,
    Observation,
    ObservationResult,
    Step,
    ToolCall,
    Trajectory,
)
from harbor.utils.trajectory_utils import format_trajectory_json
from harbor.utils.trajectory_validator import TrajectoryValidator


def redact_secrets(text: str, secrets: list[str]) -> str:
    """Remove any secret tokens/keys from text before logging or saving trajectory."""
    if not text:
        return text
    out = text
    for s in secrets:
        if s and len(s) >= 6:
            out = out.replace(s, "[REDACTED_KEY]")
    return out


class TrajectoryRecorder:
    """Maintains and atomically persists ATIF-v1.8 trajectory.json after every step."""

    def __init__(
        self,
        logs_dir: Path,
        session_id: str,
        agent_name: str,
        agent_version: str,
        default_model: str,
        secrets: list[str] | None = None,
    ) -> None:
        self.logs_dir = Path(logs_dir)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.trajectory_path = self.logs_dir / "trajectory.json"
        self.session_id = session_id
        self.agent_name = agent_name
        self.agent_version = agent_version
        self.default_model = default_model
        self.secrets = [s for s in (secrets or []) if s]

        self.steps: list[Step] = []
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_cached_tokens = 0
        self.model_usage: dict[str, ModelUsage] = {}

    def _now_iso(self) -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def _clean(self, val: str | None) -> str | None:
        if val is None:
            return None
        return redact_secrets(val, self.secrets)

    def _clean_arguments(self, value: Any) -> Any:
        if isinstance(value, str):
            return self._clean(value)
        if isinstance(value, dict):
            return {self._clean(key): self._clean_arguments(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._clean_arguments(item) for item in value]
        return value

    def add_user_step(self, message: str) -> None:
        self.steps.append(
            Step(
                step_id=len(self.steps) + 1,
                timestamp=self._now_iso(),
                source="user",
                message=self._clean(message) or "",
            )
        )
        self.save()

    def add_system_step(self, message: str) -> None:
        self.steps.append(
            Step(
                step_id=len(self.steps) + 1,
                timestamp=self._now_iso(),
                source="system",
                message=self._clean(message) or "",
            )
        )
        self.save()

    def add_agent_step(
        self,
        *,
        model_name: str,
        message: str,
        response_id: str | None = None,
        reasoning_content: str | None = None,
        reasoning_effort: str | None = None,
        tool_calls: list[dict[str, Any]] | None = None,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        cached_tokens: int = 0,
    ) -> int:
        self.total_prompt_tokens += prompt_tokens
        self.total_completion_tokens += completion_tokens
        self.total_cached_tokens += cached_tokens
        usage = self.model_usage.setdefault(model_name, ModelUsage())
        usage.n_input_tokens += prompt_tokens
        usage.n_output_tokens += completion_tokens
        usage.n_cache_tokens += cached_tokens

        tc_models: list[ToolCall] | None = None
        if tool_calls:
            tc_models = [
                ToolCall(
                    tool_call_id=tc["id"],
                    function_name=tc["name"],
                    arguments=self._clean_arguments(tc.get("arguments") or {}),
                )
                for tc in tool_calls
            ]

        step_id = len(self.steps) + 1
        self.steps.append(
            Step(
                step_id=step_id,
                timestamp=self._now_iso(),
                source="agent",
                model_name=model_name,
                reasoning_effort=reasoning_effort,
                reasoning_content=self._clean(reasoning_content),
                message=self._clean(message) or "",
                tool_calls=tc_models,
                metrics=Metrics(
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    cached_tokens=cached_tokens,
                ),
                llm_call_count=1,
                extra={"response_id": self._clean(response_id)} if response_id else None,
            )
        )
        self.save()
        return step_id

    def add_tool_observation(self, step_id: int, call_id: str, content: str) -> None:
        step = self.steps[step_id - 1]
        result = ObservationResult(source_call_id=call_id, content=self._clean(content) or "")
        if step.observation is None:
            step.observation = Observation(results=[result])
        else:
            step.observation.results.append(result)
        self.save()

    def build_trajectory(self) -> Trajectory:
        return Trajectory(
            schema_version="ATIF-v1.8",
            session_id=self.session_id,
            agent=Agent(
                name=self.agent_name,
                version=self.agent_version,
                model_name=self.default_model,
            ),
            steps=self.steps,
            final_metrics=FinalMetrics(
                total_prompt_tokens=self.total_prompt_tokens,
                total_completion_tokens=self.total_completion_tokens,
                total_cached_tokens=self.total_cached_tokens,
                total_steps=len(self.steps),
            ),
        )

    def save(self) -> None:
        if not self.steps:
            return
        traj = self.build_trajectory()
        payload = format_trajectory_json(traj.model_dump(exclude_none=True))
        # Atomic write on same filesystem
        fd, tmp_name = tempfile.mkstemp(prefix=".traj_", suffix=".tmp", dir=str(self.logs_dir))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
            os.replace(tmp_name, self.trajectory_path)
        finally:
            if os.path.exists(tmp_name):
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass

    def validate(self) -> list[str]:
        if not self.trajectory_path.is_file():
            return ["trajectory.json missing"]
        validator = TrajectoryValidator()
        validator.validate(self.trajectory_path)
        return validator.get_errors()

    def populate_context(self, context: AgentContext) -> None:
        context.n_input_tokens = self.total_prompt_tokens
        context.n_output_tokens = self.total_completion_tokens
        context.n_cache_tokens = self.total_cached_tokens
        context.model_usage = dict(self.model_usage)
