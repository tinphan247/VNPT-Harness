"""Run on Linux with the submission dependencies and PYTHONPATH=submission_src."""
import asyncio
import json
import shlex
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from harbor.environments.base import ExecResult
from harbor.models.agent.context import AgentContext

from vnpt_agent.agent import SovereignAgent
from vnpt_agent.executors.cli_web_exec import run_cli_web_task
from vnpt_agent.executors.gui_exec import run_gui_task
from vnpt_agent.llm_client import GatewayLLMClient
from vnpt_agent.quota import GatewayQuota, gateway_quota
from vnpt_agent.recon import detect_mode_and_recon
from vnpt_agent.runtime import TaskEnvironment
from vnpt_agent.trajectory_writer import TrajectoryRecorder


MODELS = {role: f"vnptai-hackathon-2026/{role}" for role in ("v-flash", "v-swift", "v-pro")}


def response(response_id, *calls, content=None, finish_reason="tool_calls", tokens=10):
    tool_calls = [
        SimpleNamespace(id=f"{response_id}-{index}",
                        function=SimpleNamespace(name=name, arguments=json.dumps(args)))
        for index, (name, args) in enumerate(calls)
    ]
    message = SimpleNamespace(content=content, reasoning_content=None, tool_calls=tool_calls)
    return SimpleNamespace(
        id=response_id,
        choices=[SimpleNamespace(finish_reason=finish_reason, message=message)],
        usage=SimpleNamespace(prompt_tokens=tokens, completion_tokens=3, total_tokens=tokens + 3),
    )


class TaskFixture:
    def __init__(self, root, mode):
        self.app = root / "app"
        self.app.mkdir()
        self.mode = mode
        self.gui_events = []
        self.saved = False
        if mode == "BIZ_WEB":
            (self.app / ".session").write_text("session=fixture", encoding="utf-8")

    async def exec(self, command, *, timeout_sec):
        if command.startswith("echo GUI_TOKEN"):
            return ExecResult(return_code=0, stdout=(
                f"GUI_TOKEN={int(self.mode == 'GUI_HTTP')} X11_SOCK={int(self.mode == 'GUI_X11')} "
                f"SESSION={int(self.mode == 'BIZ_WEB')} OUT_.pr1-harness-fix-4d3b=0"))
        if command.startswith("cat /app/.gui_token"):
            return ExecResult(return_code=0, stdout="fixture-token")
        if command.startswith("which xdotool"):
            return ExecResult(return_code=0, stdout="/usr/bin/xdotool")
        if "/v1/screenshot" in command or '["import", "-window", "root"' in command:
            self.gui_events.append("screenshot")
            return ExecResult(return_code=0, stdout=json.dumps({
                "w": 1280, "h": 720, "b64": "U0FWRUQ=" if self.saved else "SU5JVElBTA==",
            }))
        if "/v1/action" in command or command.startswith("DISPLAY="):
            self.gui_events.append("action")
            self.saved = True
            return ExecResult(return_code=0, stdout="ok")
        process = await asyncio.create_subprocess_exec(
            "sh", "-c", command.replace("/app", str(self.app)),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await process.communicate()
        return ExecResult(return_code=process.returncode, stdout=stdout.decode(), stderr=stderr.decode())


class HarnessRegressions(unittest.IsolatedAsyncioTestCase):
    async def run_fixture(self, mode, instruction, replies):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        fixture = TaskFixture(root, mode)
        deadline = time.monotonic() + 15
        environment = TaskEnvironment(fixture, deadline, reserve_sec=2)
        mock_chat = AsyncMock(side_effect=replies)
        recorder = TrajectoryRecorder(root / "logs", "fixture", "test", "1", MODELS["v-flash"])
        with patch("vnpt_agent.llm_client.AsyncOpenAI") as client_factory:
            client_factory.return_value.chat.completions.create = mock_chat
            llm = GatewayLLMClient(
                "https://test.invalid/v1", "fixture-key", MODELS, deadline, 2,
                GatewayQuota(20, 200_000), recorder,
            )
            recon = await detect_mode_and_recon(environment, instruction)
            self.assertEqual(recon.mode, mode)
            executor = run_gui_task if mode.startswith("GUI") else run_cli_web_task
            await executor(environment=environment, llm=llm, recorder=recorder,
                           instruction=instruction, recon=recon)
        self.assertEqual(recorder.validate(), [])
        return fixture, mock_chat, recorder

    async def test_cli_shell_and_verifier(self):
        fixture, _, recorder = await self.run_fixture("PLAIN_CLI", "Write /app/output/answer.json", [
            response("truncated", finish_reason="length", tokens=123),
            response("write", ("run_shell", {"command": """printf '%s' '{"ok":true}' > /app/output/answer.json"""})),
            response("done", ("finish", {"summary": "Verified"})),
        ])
        self.assertEqual(json.loads((fixture.app / "output/answer.json").read_text()), {"ok": True})
        trajectory = json.loads(recorder.trajectory_path.read_text())
        self.assertEqual([step["extra"]["response_id"] for step in trajectory["steps"] if "extra" in step],
                         ["truncated", "write", "done"])
        context = AgentContext()
        recorder.populate_context(context)
        self.assertEqual((context.n_input_tokens, context.n_output_tokens), (143, 9))
        self.assertIn("Verified outputs OK", trajectory["steps"][-1]["observation"]["results"][0]["content"])

    async def test_web_recon_and_output_verification(self):
        fixture, chat, _ = await self.run_fixture("BIZ_WEB", "Read http://shop.local:8080 and write /app/output/answer.json", [
            response("write", ("run_shell", {"command": """test -s /app/.session && printf '{}' > /app/output/answer.json"""})),
            response("done", ("finish", {"summary": "Verified"})),
        ])
        self.assertTrue((fixture.app / "output/answer.json").is_file())
        first_prompt = chat.call_args_list[0].kwargs["messages"][1]["content"]
        self.assertIn("Session present: True", first_prompt)
        self.assertIn("Files under /app", first_prompt)
        self.assertNotIn("session=fixture", first_prompt)

    async def test_gui_http_preserves_instruction_and_restricts_outputs(self):
        instruction = "Process department A only using gui.local:8000. Write /app/output/answer.json."
        fixture, chat, _ = await self.run_fixture("GUI_HTTP", instruction, [
            response("action", ("gui_action", {"action": "click", "x": 100, "y": 100}),
                     ("finish", {"summary": "Premature"})),
            response("wrong", ("write_output_json", {"path": "/app/output/other.json", "data": {}})),
            response("right", ("write_output_json", {"path": "/app/output/answer.json", "data": {"saved": True}})),
            response("done", ("finish", {"summary": "Saved confirmation visible"})),
        ])
        self.assertEqual(fixture.gui_events, ["screenshot", "action", "screenshot"])
        self.assertFalse((fixture.app / "output/other.json").exists())
        self.assertEqual(json.loads((fixture.app / "output/answer.json").read_text()), {"saved": True})
        self.assertIn(instruction, chat.call_args_list[1].kwargs["messages"][1]["content"])

    async def test_gui_x11_waits_to_verify_saved_screen(self):
        fixture, chat, _ = await self.run_fixture("GUI_X11", "Save in the app using DISPLAY=:99.", [
            response("blocked", ("write_output_json", {"path": "/app/output/answer.json", "data": {}})),
            response("action", ("gui_action", {"action": "key", "key": "Return"}),
                     ("finish", {"summary": "Premature"})),
            response("done", ("finish", {"summary": "Saved confirmation visible"})),
        ])
        self.assertTrue(fixture.saved)
        self.assertEqual(fixture.gui_events, ["screenshot", "action", "screenshot"])
        self.assertFalse((fixture.app / "output").exists())
        advertised = chat.call_args_list[0].kwargs["tools"]
        self.assertNotIn("write_output_json", [tool["function"]["name"] for tool in advertised])
        last_messages = chat.call_args.kwargs["messages"]
        self.assertIn("fresh screenshot", str(last_messages))
        self.assertIn("U0FWRUQ=", str(last_messages))

    async def test_quota_and_deadline(self):
        public = gateway_quota("1", "https://test.invalid", "fixture")
        self.assertIs(public, gateway_quota("1", "https://test.invalid", "fixture"))
        self.assertIsNot(gateway_quota("2", "https://test.invalid", "fixture"),
                         gateway_quota("2", "https://test.invalid", "fixture"))
        for _ in range(20):
            await public.reserve(1, time.monotonic() + 5)
        with self.assertRaises(TimeoutError):
            await public.reserve(1, time.monotonic() + 5)
        quota = GatewayQuota(20, 10)
        await quota.reserve(7, time.monotonic() + 5)
        with self.assertRaises(TimeoutError):
            await quota.reserve(4, time.monotonic() + 5)

        command_runner = SimpleNamespace(exec=AsyncMock(return_value=ExecResult(return_code=0)))
        budgeted = TaskEnvironment(command_runner, time.monotonic() + 4, reserve_sec=2)
        await budgeted.exec("true", timeout_sec=120)
        self.assertLessEqual(command_runner.exec.call_args.kwargs["timeout_sec"], 2)
        await budgeted.exec("true", timeout_sec=120, finalizing=True)
        self.assertLessEqual(command_runner.exec.call_args.kwargs["timeout_sec"], 4)

    def test_harbor_can_instantiate_agent(self):
        with tempfile.TemporaryDirectory() as root:
            agent = SovereignAgent(logs_dir=Path(root), model_name=f"openai/{MODELS['v-flash']}")
            self.assertEqual(agent.name(), "sovereign-agent")
