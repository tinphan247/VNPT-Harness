"""SovereignAgent: Harbor BaseAgent implementation for VNPT AI Hackathon Track 2."""
from __future__ import annotations

import os
import time
from typing import ClassVar

import openai
from harbor.agents.base import AgentCapabilities, BaseAgent
from harbor.agents.terminus_2.terminus_2 import Terminus2
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

from . import __version__
from .executors.cli_web_exec import run_cli_web_task
from .executors.gui_exec import run_gui_task
from .llm_client import GatewayLLMClient, resolve_models
from .quota import gateway_quota
from .recon import detect_mode_and_recon
from .runtime import TaskEnvironment
from .trajectory_writer import TrajectoryRecorder

INFRA_ERROR_TYPES = (
    openai.RateLimitError,
    openai.APIConnectionError,
    openai.InternalServerError,
)


class SovereignAgent(BaseAgent):
    """Multi-mode agent harness supporting PLAIN_CLI, BIZ_WEB, GUI_HTTP, and GUI_X11."""

    MODEL_CONNECTION = Terminus2.MODEL_CONNECTION
    capabilities: ClassVar[AgentCapabilities] = AgentCapabilities(
        base_url=True,
        atif=True,
    )

    @staticmethod
    def name() -> str:
        return "sovereign-agent"

    def version(self) -> str:
        return __version__

    async def setup(self, environment: BaseEnvironment) -> None:
        return None

    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        timeout_sec = float(os.environ.get("TRACK2_TASK_TIMEOUT_SEC", "600"))
        deadline = time.monotonic() + timeout_sec
        reserve_sec = min(25.0, timeout_sec / 4)
        task_environment = TaskEnvironment(environment, deadline, reserve_sec)
        # Set TRACK2_ROUND=2 in the Private image. Unspecified runs use Public limits.
        round_number = os.environ.get("TRACK2_ROUND", "1")

        base_url = self.model_connection.resolved_base_url
        api_key = self.model_connection.api_key
        models = resolve_models(
            raw_models=os.environ.get("VNPTAI_MODELS"),
            fallback_model=self.model_connection.model_id,
        )
        default_model = models.get("v-swift") or next(iter(models.values()))

        recorder = TrajectoryRecorder(
            logs_dir=self.logs_dir,
            session_id=self.session_id or "sovereign-session",
            agent_name=self.name(),
            agent_version=self.version(),
            default_model=default_model,
            secrets=[api_key],
        )

        llm = GatewayLLMClient(
            base_url=base_url,
            api_key=api_key,
            models=models,
            deadline_monotonic=deadline,
            reserve_sec=reserve_sec,
            quota=gateway_quota(round_number, base_url, api_key),
            recorder=recorder,
        )

        try:
            recorder.add_system_step("Started task.")
            recon = await detect_mode_and_recon(task_environment, instruction)
            if recon.mode in ("GUI_HTTP", "GUI_X11"):
                await run_gui_task(
                    environment=task_environment,
                    llm=llm,
                    recorder=recorder,
                    instruction=instruction,
                    recon=recon,
                )
            else:
                await run_cli_web_task(
                    environment=task_environment,
                    llm=llm,
                    recorder=recorder,
                    instruction=instruction,
                    recon=recon,
                )
        except INFRA_ERROR_TYPES as infra_err:
            error_type = type(infra_err).__name__
            if round_number != "2":
                recorder.add_system_step(f"Infra error propagated for retry: {error_type}")
                raise
            recorder.add_system_step(f"Stopped after gateway failure: {error_type}")
        except TimeoutError:
            recorder.add_system_step("Stopped cleanly near task deadline.")
        finally:
            recorder.save()
            recorder.populate_context(context)
            await llm.client.close()
