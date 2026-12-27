"""Executor for PLAIN_CLI and BIZ_WEB tasks."""
from __future__ import annotations

import base64
import json
import shlex
from typing import Any

from harbor.environments.base import BaseEnvironment

from ..llm_client import GatewayLLMClient
from ..recon import ReconInfo
from ..result_verifier import verify_expected_outputs
from ..trajectory_writer import TrajectoryRecorder

CLI_WEB_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "run_shell",
            "description": (
                "Execute a bash command inside the task container. Use /tmp/agent_work for scratch files "
                "and scripts. Do not modify original input files unless explicitly instructed."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Bash command to run"},
                    "timeout_sec": {"type": "integer", "description": "Timeout in seconds (default 60)"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_image",
            "description": (
                "Read an image file (PNG/JPG) from the container to inspect its visual content "
                "(e.g., scanned invoice, seal, signature, notice)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Absolute path to image file in container"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish",
            "description": "Call ONLY when all required outputs and web state updates are written and verified.",
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {"type": "string", "description": "Brief summary of completed outputs"},
                },
                "required": ["summary"],
            },
        },
    },
]

SYSTEM_PROMPT = """Bạn là AI Agent thực thi nhiệm vụ tự động trong container Linux cho VNPT AI Hackathon Track 2.
Quy tắc bắt buộc:
1. Chỉ chấm kết quả thực tế (tệp trong /app/output/ hoặc trạng thái đã lưu trên web app), KHÔNG chấm lời bạn nói.
2. KHÔNG sửa đổi, di chuyển hoặc tạo tệp nháp trong /app/files/, /app/du_lieu_cu/, /app/backup/ (trừ khi đề bài yêu cầu ghi trực tiếp vào tệp đó). Mọi script, tệp tạm phải đặt trong /tmp/agent_work/.
3. Khi xuất tệp cuối ra /app/output/ (hoặc tệp đích), ghi ra tệp tạm cùng thư mục/filesystem rồi dùng `mv` nguyên tử; đảm bảo đúng tên cột, mã hóa UTF-8, số tiền/số lượng là số nguyên chuẩn.
4. Mọi phép tính số học, lọc bảng Excel/CSV, chuyển mã tiếng Việt, tổng hợp dữ liệu PHẢI viết script Python chạy trong `run_shell` để đảm bảo chính xác 100%, không tính nhẩm.
5. Nếu là bài BIZ_WEB: đọc hết quy chế (PDF/ảnh) trước khi thao tác; với bài chỉ tra cứu, TUYỆT ĐỐI KHÔNG gửi request POST/PUT/DELETE làm đổi dữ liệu; với bài cập nhật/duyệt/gửi mail, kiểm tra điều kiện và đọc lại trạng thái sau khi sửa, tránh gửi trùng.
6. Nếu có tệp ảnh (.png/.jpg), gọi `inspect_image` để đọc trực tiếp nội dung ảnh.
7. Trước khi gọi `finish`, hãy tự kiểm tra lại tệp đầu ra / trạng thái web."""


def _compact_history(messages: list[dict[str, Any]], max_keep_tail: int = 14) -> list[dict[str, Any]]:
    """Keep system + initial user task + recent turns; drop old base64 images to save tokens."""
    if len(messages) <= max_keep_tail + 2:
        cleaned = []
        for idx, m in enumerate(messages):
            if m.get("role") == "user" and isinstance(m.get("content"), list) and idx < len(messages) - 2:
                cleaned.append({"role": "user", "content": "[Ảnh trước đó đã được xử lý]"})
            else:
                cleaned.append(m)
        return cleaned

    head = messages[:2]
    tail = messages[-max_keep_tail:]
    # Ensure tail starts cleanly on an assistant or user message (not orphaned tool message)
    while tail and tail[0].get("role") == "tool":
        tail = tail[1:]

    summary_msg = {
        "role": "user",
        "content": "[Lịch sử các bước trung gian trước đó đã được rút gọn để tiết kiệm ngữ cảnh. Hãy tiếp tục từ trạng thái hiện tại.]",
    }
    compacted = head + [summary_msg] + tail
    out = []
    for idx, m in enumerate(compacted):
        if m.get("role") == "user" and isinstance(m.get("content"), list) and idx < len(compacted) - 2:
            out.append({"role": "user", "content": "[Ảnh trước đó đã được xử lý]"})
        else:
            out.append(m)
    return out


async def _exec_inspect_image(environment: BaseEnvironment, path: str) -> tuple[str, str | None]:
    """Read and optionally downscale an image inside container, returning (status_text, base64_png_or_none)."""
    py_script = (
        "import base64, io, os, sys; p=sys.argv[1]; "
        "assert os.path.isfile(p), f'Missing {p}'; "
        "from PIL import Image; im=Image.open(p); "
        "w,h=im.size; "
        "scale=min(1.0, 1280.0/max(w,h)); "
        "im=im.resize((int(w*scale), int(h*scale))) if scale<1.0 else im; "
        "buf=io.BytesIO(); im.save(buf, format='PNG', optimize=True); "
        "print(base64.b64encode(buf.getvalue()).decode())"
    )
    res = await environment.exec(f"python3 -c {shlex.quote(py_script)} {shlex.quote(path)}", timeout_sec=20)
    b64 = (res.stdout or "").strip()
    if res.return_code == 0 and b64 and len(b64) < 3_000_000:
        return f"Loaded image {path} successfully.", b64
    # Fallback raw base64 if PIL not installed in task container
    raw_res = await environment.exec(f"base64 -w0 {shlex.quote(path)} 2>/dev/null || base64 {shlex.quote(path)}", timeout_sec=15)
    raw_b64 = (raw_res.stdout or "").strip().replace("\n", "")
    if raw_res.return_code == 0 and raw_b64 and len(raw_b64) < 3_000_000:
        return f"Loaded raw image {path}.", raw_b64
    return f"Failed to read image {path}: {(res.stderr or raw_res.stderr or '')[:300]}", None


async def run_cli_web_task(
    *,
    environment: BaseEnvironment,
    llm: GatewayLLMClient,
    recorder: TrajectoryRecorder,
    instruction: str,
    recon: ReconInfo,
) -> None:
    await environment.exec("mkdir -p /tmp/agent_work /app/output", timeout_sec=10)

    user_prompt = (
        f"## ĐỀ BÀI\n{instruction}\n\n"
        f"## THÔNG TIN MÔI TRƯỜNG (RECON)\n{recon.summary}\n\n"
        "Hãy thực hiện nhiệm vụ từng bước, viết script Python trong `/tmp/agent_work/` để xử lý chính xác "
        "và kiểm tra kỹ trước khi gọi `finish`."
    )
    recorder.add_system_step(SYSTEM_PROMPT)
    recorder.add_user_step(user_prompt)

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    max_steps = 28
    verified_once = False

    for step_idx in range(max_steps):
        if llm.usable_remaining_sec() <= 8.0:
            break

        # Use v-pro for initial complex planning (step 0) if policy/PDF/web involved, else v-flash for fast coding
        if step_idx == 0 and (".pdf" in instruction.lower() or recon.mode == "BIZ_WEB"):
            role = "v-pro"
            effort = "low"
        else:
            role = "v-flash"
            effort = None

        compacted = _compact_history(messages)
        result = await llm.chat(
            role=role,
            messages=compacted,
            tools=CLI_WEB_TOOLS,
            tool_choice="auto",
            max_tokens=4096,
            temperature=0.0,
            reasoning_effort=effort,
        )

        # Append assistant message verbatim for OpenAI tool_calls protocol
        assistant_msg: dict[str, Any] = {"role": "assistant", "content": result.content}
        if result.tool_calls:
            assistant_msg["tool_calls"] = [
                {
                    "id": tc["id"],
                    "type": "function",
                    "function": {"name": tc["name"], "arguments": tc["raw_arguments"]},
                }
                for tc in result.tool_calls
            ]
        messages.append(assistant_msg)

        if not result.tool_calls:
            recorder.add_agent_step(
                model_name=result.model,
                message=result.content or "",
                response_id=result.response_id,
                reasoning_content=result.reasoning_content,
                reasoning_effort=effort,
                prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
                cached_tokens=result.cached_tokens,
            )
            # Nudge once if outputs not verified yet
            ok, vmsg = await verify_expected_outputs(environment, recon.expected_outputs)
            if ok and verified_once:
                break
            verified_once = ok
            nudge = (
                f"Kiểm tra đầu ra: {'OK' if ok else 'CHƯA ĐẠT'}\n{vmsg}\n"
                "Hãy hoàn tất tệp/trạng thái còn thiếu hoặc gọi `finish` nếu đã xong hoàn toàn."
            )
            messages.append({"role": "user", "content": nudge})
            continue

        observations: list[tuple[str | None, str]] = []
        pending_images: list[tuple[str, str]] = []
        finished = False

        for tc in result.tool_calls:
            cid = tc["id"]
            name = tc["name"]
            args = tc["arguments"]

            if "_error" in args:
                obs_text = f"Tool argument error: {args['_error']}. Please return valid JSON."
                messages.append({"role": "tool", "tool_call_id": cid, "content": obs_text})
                observations.append((cid, obs_text))
                continue

            if name == "run_shell":
                cmd = str(args.get("command", ""))
                tsec = min(120, max(10, int(args.get("timeout_sec") or 60)))
                ex = await environment.exec(cmd, timeout_sec=tsec)
                out_parts = []
                if ex.stdout:
                    out_parts.append(f"STDOUT:\n{ex.stdout[:6000]}")
                if ex.stderr:
                    out_parts.append(f"STDERR:\n{ex.stderr[:3000]}")
                obs_text = f"exit_code={ex.return_code}\n" + ("\n".join(out_parts) if out_parts else "(no output)")
                messages.append({"role": "tool", "tool_call_id": cid, "content": obs_text})
                observations.append((cid, obs_text))

            elif name == "inspect_image":
                img_path = str(args.get("path", ""))
                status_text, b64 = await _exec_inspect_image(environment, img_path)
                messages.append({"role": "tool", "tool_call_id": cid, "content": status_text})
                observations.append((cid, status_text))
                if b64:
                    pending_images.append((img_path, b64))

            elif name == "finish":
                ok, vmsg = await verify_expected_outputs(environment, recon.expected_outputs)
                if ok:
                    obs_text = f"Verified outputs OK:\n{vmsg}"
                    messages.append({"role": "tool", "tool_call_id": cid, "content": obs_text})
                    observations.append((cid, obs_text))
                    finished = True
                else:
                    obs_text = f"CANNOT FINISH YET — Output verification failed:\n{vmsg}\nFix the missing/invalid outputs first."
                    messages.append({"role": "tool", "tool_call_id": cid, "content": obs_text})
                    observations.append((cid, obs_text))
            else:
                obs_text = f"Unknown tool: {name}"
                messages.append({"role": "tool", "tool_call_id": cid, "content": obs_text})
                observations.append((cid, obs_text))

        recorder.add_agent_step(
            model_name=result.model,
            message=result.content or "",
            response_id=result.response_id,
            reasoning_content=result.reasoning_content,
            reasoning_effort=effort,
            tool_calls=result.tool_calls,
            observations=observations,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            cached_tokens=result.cached_tokens,
        )

        # Attach inspected images in a user message right after tool responses
        if pending_images and not finished:
            content_parts: list[dict[str, Any]] = []
            for img_path, b64 in pending_images:
                content_parts.append({"type": "text", "text": f"Nội dung ảnh `{img_path}`:"})
                content_parts.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})
            messages.append({"role": "user", "content": content_parts})

        if finished:
            break
