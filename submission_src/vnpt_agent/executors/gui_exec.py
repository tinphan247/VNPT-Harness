"""Unified GUI executor for GUI_HTTP (gui.local:8000) and GUI_X11 (DISPLAY=:99).

Strictly respects contest rules:
- Screen-only interaction (screenshots + mouse/keyboard actions).
- NEVER inspects GUI app source files, DOM, SQLite/DB, or internal APIs.
- Only writes /app/output/... files if explicitly required by instruction.md.
"""
from __future__ import annotations

import json
import re
import shlex
from typing import Any

from harbor.environments.base import BaseEnvironment

from ..llm_client import GatewayLLMClient
from ..recon import ReconInfo
from ..result_verifier import verify_expected_outputs
from ..trajectory_writer import TrajectoryRecorder

GUI_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "gui_action",
            "description": (
                "Perform a mouse or keyboard action on the virtual desktop and return a fresh screenshot. "
                "Coordinates (x, y) are in the original screen resolution shown on the ruler (e.g. 1280x720 or 1280x800)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["click", "double_click", "type", "key", "scroll", "drag", "wait", "screenshot"],
                    },
                    "x": {"type": "integer", "description": "Single integer X coordinate ONLY (e.g. 270). Do NOT include y."},
                    "y": {"type": "integer", "description": "Single integer Y coordinate ONLY (e.g. 301)."},
                    "end_x": {"type": "integer", "description": "End X for drag"},
                    "end_y": {"type": "integer", "description": "End Y for drag"},
                    "text": {"type": "string", "description": "Text to type (for action='type')"},
                    "key": {"type": "string", "description": "Key name e.g. Return, Tab, ctrl+a, BackSpace, Page_Down"},
                    "delta_y": {"type": "integer", "description": "Scroll amount (negative=up, positive=down)"},
                    "ms": {"type": "integer", "description": "Wait duration in ms (for action='wait')"},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_output_json",
            "description": (
                "Atomically write a JSON object to an explicit /app/output/... path required by the instruction. "
                "Only use when the instruction asks for an output file."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Target path under /app/output/"},
                    "data": {"type": "object", "description": "JSON object to write"},
                },
                "required": ["path", "data"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish",
            "description": "Call ONLY after confirming all GUI actions are saved and any required /app/output file is written.",
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {"type": "string"},
                },
                "required": ["summary"],
            },
        },
    },
]

GUI_SYSTEM_PROMPT = """Bạn là AI Agent thao tác trên giao diện đồ họa (GUI) cho VNPT AI Hackathon Track 2.
Quy tắc bắt buộc:
1. Chỉ quan sát màn hình qua ảnh chụp và điều khiển bằng chuột/bàn phím (`gui_action`).
2. Đường kẻ lưới tọa độ (x, y) được vẽ sẵn trên ảnh đúng theo độ phân giải gốc của màn hình; hãy đọc chính xác tọa độ tâm nút/ô nhập liệu để click.
3. Sau khi điền form hoặc bấm Duyệt/Từ chối/Lưu đáp án, LUÔN kiểm tra lại ảnh màn hình kế tiếp để chắc chắn thao tác đã được lưu thành công.
4. Nếu đề bài yêu cầu ghi thêm tệp tổng hợp vào `/app/output/...`, dùng `write_output_json` sau khi đã xử lý xong trên GUI.
5. Không thao tác lên các phiếu/hồ sơ ngoài phạm vi đề bài yêu cầu."""


async def _capture_and_overlay_http(
    environment: BaseEnvironment, gui_url: str, token: str
) -> tuple[bool, str, str | None]:
    """Capture screenshot from gui.local:8000, draw coordinate grid, downscale slightly for token efficiency."""
    py = r'''
import base64, io, json, sys, urllib.request
url, tok = sys.argv[1], sys.argv[2]
req = urllib.request.Request(f"{url}/v1/screenshot", headers={"Authorization": f"Bearer {tok}"})
with urllib.request.urlopen(req, timeout=15) as r:
    raw = r.read()
try:
    from PIL import Image, ImageDraw
    im = Image.open(io.BytesIO(raw)).convert("RGB")
    w, h = im.size
    draw = ImageDraw.Draw(im)
    for x in range(100, w, 100):
        draw.line([(x, 0), (x, h)], fill=(220, 60, 60), width=1)
        draw.rectangle([(x + 1, 1), (x + 28, 13)], fill=(255, 255, 255))
        draw.text((x + 3, 2), str(x), fill=(200, 0, 0))
    for y in range(100, h, 100):
        draw.line([(0, y), (w, y)], fill=(220, 60, 60), width=1)
        draw.rectangle([(1, y + 1), (28, y + 13)], fill=(255, 255, 255))
        draw.text((3, y + 2), str(y), fill=(200, 0, 0))
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode()
    print(json.dumps({"ok": True, "w": w, "h": h, "b64": b64}))
except Exception as e:
    print(json.dumps({"ok": True, "w": 1280, "h": 720, "b64": base64.b64encode(raw).decode(), "note": str(e)}))
'''
    res = await environment.exec(
        f"python3 -c {shlex.quote(py)} {shlex.quote(gui_url)} {shlex.quote(token)}",
        timeout_sec=20,
    )
    try:
        d = json.loads((res.stdout or "").strip())
        return True, f"Screen {d.get('w')}x{d.get('h')}", d.get("b64")
    except Exception:
        return False, f"Screenshot HTTP error: {(res.stderr or res.stdout or '')[:300]}", None


def _to_int(val: Any, default: int | None = None) -> int | None:
    if val is None:
        return default
    if isinstance(val, (int, float)):
        return int(round(val))
    m = re.search(r"-?\d+(?:\.\d+)?", str(val))
    if not m:
        return default
    return int(round(float(m.group(0))))


def _extract_xy(args: dict[str, Any]) -> tuple[int | None, int | None]:
    """Extract (x, y) even if the model packed 'x, y' into the x field."""
    raw_x = args.get("x")
    raw_y = args.get("y")
    if raw_y is None and isinstance(raw_x, str):
        nums = re.findall(r"-?\d+(?:\.\d+)?", raw_x)
        if len(nums) >= 2:
            return int(round(float(nums[0]))), int(round(float(nums[1])))
    return _to_int(raw_x), _to_int(raw_y)


async def _exec_gui_http_action(
    environment: BaseEnvironment, gui_url: str, token: str, args: dict[str, Any]
) -> str:
    act = args.get("action")
    if act == "screenshot":
        return "Captured fresh screenshot."
    payload: dict[str, Any] = {"type": act}
    x, y = _extract_xy(args)
    if x is not None:
        payload["x"] = x
    if y is not None:
        payload["y"] = y
    if act in ("click", "double_click", "drag") and (x is None or y is None):
        return f"Error: action '{act}' requires both integer x and integer y."
    for k in ("end_x", "end_y", "delta_y", "ms"):
        if k in args and args[k] is not None:
            iv = _to_int(args[k])
            if iv is not None:
                payload[k] = iv
    for k in ("text", "key"):
        if k in args and args[k] is not None:
            payload[k] = str(args[k])
    py = r'''
import json, sys, urllib.request
url, tok, body = sys.argv[1], sys.argv[2], sys.argv[3].encode()
req = urllib.request.Request(
    f"{url}/v1/action",
    data=body,
    headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
    method="POST",
)
with urllib.request.urlopen(req, timeout=20) as r:
    print(r.read().decode("utf-8", errors="replace"))
'''
    res = await environment.exec(
        f"python3 -c {shlex.quote(py)} {shlex.quote(gui_url)} {shlex.quote(token)} {shlex.quote(json.dumps(payload))}",
        timeout_sec=25,
    )
    return f"Action {act} exit={res.return_code}: {(res.stdout or res.stderr or '').strip()[:300]}"


async def _capture_and_overlay_x11(environment: BaseEnvironment) -> tuple[bool, str, str | None]:
    py = r'''
import base64, io, json, os, subprocess
os.makedirs("/tmp/agent_work", exist_ok=True)
env = {**os.environ, "DISPLAY": os.environ.get("DISPLAY") or ":99"}
subprocess.run(["import", "-window", "root", "/tmp/agent_work/screen.png"], env=env, check=True, timeout=15)
raw = open("/tmp/agent_work/screen.png", "rb").read()
try:
    from PIL import Image, ImageDraw
    im = Image.open(io.BytesIO(raw)).convert("RGB")
    w, h = im.size
    draw = ImageDraw.Draw(im)
    for x in range(100, w, 100):
        draw.line([(x, 0), (x, h)], fill=(220, 60, 60), width=1)
        draw.rectangle([(x + 1, 1), (x + 28, 13)], fill=(255, 255, 255))
        draw.text((x + 3, 2), str(x), fill=(200, 0, 0))
    for y in range(100, h, 100):
        draw.line([(0, y), (w, y)], fill=(220, 60, 60), width=1)
        draw.rectangle([(1, y + 1), (28, y + 13)], fill=(255, 255, 255))
        draw.text((3, y + 2), str(y), fill=(200, 0, 0))
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode()
    print(json.dumps({"ok": True, "w": w, "h": h, "b64": b64}))
except Exception:
    print(json.dumps({"ok": True, "w": 1280, "h": 800, "b64": base64.b64encode(raw).decode()}))
'''
    res = await environment.exec(f"python3 -c {shlex.quote(py)}", timeout_sec=20)
    try:
        d = json.loads((res.stdout or "").strip())
        return True, f"Screen {d.get('w')}x{d.get('h')}", d.get("b64")
    except Exception:
        return False, f"X11 screenshot error: {(res.stderr or res.stdout or '')[:300]}", None


async def _exec_gui_x11_action(environment: BaseEnvironment, args: dict[str, Any]) -> str:
    act = args.get("action")
    if act == "screenshot":
        return "Captured fresh screenshot."
    x, y = _extract_xy(args)
    if act in ("click", "double_click", "drag") and (x is None or y is None):
        return f"Error: action '{act}' requires both integer x and integer y."
    cmds = []
    if act == "click" and x is not None and y is not None:
        cmds.append(f"xdotool mousemove {x} {y} click 1")
    elif act == "double_click" and x is not None and y is not None:
        cmds.append(f"xdotool mousemove {x} {y} click --repeat 2 1")
    elif act == "type":
        txt = str(args.get("text", ""))
        if x is not None and y is not None:
            cmds.append(f"xdotool mousemove {x} {y} click 1")
        if any(ord(c) > 127 for c in txt):
            # Use xclip + Ctrl+V for Vietnamese Unicode characters if xclip exists
            cmds.append(
                f"if command -v xclip >/dev/null 2>&1; then "
                f"printf '%s' {shlex.quote(txt)} | xclip -selection clipboard && xdotool key ctrl+v; "
                f"else xdotool type --delay 20 {shlex.quote(txt)}; fi"
            )
        else:
            cmds.append(f"xdotool type --delay 20 {shlex.quote(txt)}")
    elif act == "key":
        k = str(args.get("key", "Return"))
        cmds.append(f"xdotool key {shlex.quote(k)}")
    elif act == "scroll":
        dy = _to_int(args.get("delta_y"), 3) or 3
        btn = "5" if dy > 0 else "4"
        cnt = max(1, min(10, abs(dy)))
        if x is not None and y is not None:
            cmds.append(f"xdotool mousemove {x} {y}")
        cmds.append(f"xdotool click --repeat {cnt} {btn}")
    elif act == "drag" and x is not None and y is not None:
        ex = _to_int(args.get("end_x"), x)
        ey = _to_int(args.get("end_y"), y)
        cmds.append(f"xdotool mousemove {x} {y} mousedown 1 mousemove {ex} {ey} mouseup 1")
    elif act == "wait":
        ms = max(100, min(5000, _to_int(args.get("ms"), 1000) or 1000))
        cmds.append(f"sleep {ms / 1000.0:.2f}")

    full_cmd = "DISPLAY=${DISPLAY:-:99} " + " && ".join(cmds) if cmds else "true"
    res = await environment.exec(full_cmd, timeout_sec=15)
    return f"X11 {act} exit={res.return_code}: {(res.stderr or '').strip()[:200]}"


def _compact_gui_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep only the latest 1 screenshot image in messages to stay well under 64K tokens."""
    last_img_idx = -1
    for i, m in enumerate(messages):
        if m.get("role") == "user" and isinstance(m.get("content"), list):
            last_img_idx = i
    out = []
    for i, m in enumerate(messages):
        if m.get("role") == "user" and isinstance(m.get("content"), list) and i < last_img_idx:
            out.append({"role": "user", "content": "[Ảnh màn hình cũ đã lược bỏ để tiết kiệm token]"})
        else:
            out.append(m)
    if len(out) > 22:
        head = out[:2]
        tail = out[-16:]
        while tail and tail[0].get("role") == "tool":
            tail = tail[1:]
        out = head + [{"role": "user", "content": "[Các bước GUI cũ đã rút gọn]"}] + tail
    return out


async def run_gui_task(
    *,
    environment: BaseEnvironment,
    llm: GatewayLLMClient,
    recorder: TrajectoryRecorder,
    instruction: str,
    recon: ReconInfo,
) -> None:
    is_http = recon.mode == "GUI_HTTP"

    async def snap() -> tuple[bool, str, str | None]:
        if is_http:
            return await _capture_and_overlay_http(environment, recon.gui_url or "http://gui.local:8000", recon.gui_token or "")
        return await _capture_and_overlay_x11(environment)

    ok, screen_info, b64 = await snap()
    user_intro = (
        f"## ĐỀ BÀI GUI ({recon.mode})\n{instruction}\n\n"
        f"Độ phân giải gốc: {screen_info}. Lưới đỏ đánh dấu tọa độ gốc (bước 100px). "
        f"Các tệp đầu ra cần ghi (nếu đề yêu cầu): {recon.expected_outputs}."
    )
    recorder.add_system_step(GUI_SYSTEM_PROMPT)
    recorder.add_user_step(user_intro)

    first_content: Any = user_intro
    if ok and b64:
        first_content = [
            {"type": "text", "text": user_intro},
            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
        ]

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": GUI_SYSTEM_PROMPT},
        {"role": "user", "content": first_content},
    ]

    max_steps = 30
    recent_actions: list[str] = []
    escalate_next = False
    for _step in range(max_steps):
        if llm.usable_remaining_sec() <= 8.0:
            break

        compacted = _compact_gui_messages(messages)
        if escalate_next:
            role = "v-pro"
            effort = "low"
            escalate_next = False
        else:
            role = "v-swift"
            effort = None
        result = await llm.chat(
            role=role,
            messages=compacted,
            tools=GUI_TOOLS,
            tool_choice="auto",
            max_tokens=2048,
            temperature=0.0,
            reasoning_effort=effort,
        )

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
                prompt_tokens=result.prompt_tokens,
                completion_tokens=result.completion_tokens,
                cached_tokens=result.cached_tokens,
            )
            messages.append({"role": "user", "content": "Hãy dùng `gui_action`, `write_output_json` hoặc gọi `finish`."})
            continue

        observations: list[tuple[str | None, str]] = []
        need_snap = False
        finished = False

        for tc in result.tool_calls:
            cid = tc["id"]
            name = tc["name"]
            args = tc["arguments"]

            if "_error" in args:
                obs_text = f"Tool argument error: {args['_error']}"
                messages.append({"role": "tool", "tool_call_id": cid, "content": obs_text})
                observations.append((cid, obs_text))
                continue

            if name == "gui_action":
                if is_http:
                    obs_text = await _exec_gui_http_action(
                        environment, recon.gui_url or "http://gui.local:8000", recon.gui_token or "", args
                    )
                else:
                    obs_text = await _exec_gui_x11_action(environment, args)
                messages.append({"role": "tool", "tool_call_id": cid, "content": obs_text})
                observations.append((cid, obs_text))
                need_snap = True

            elif name == "write_output_json":
                out_path = str(args.get("path", ""))
                data_obj = args.get("data")
                if not out_path.startswith("/app/output/"):
                    obs_text = "Error: path must be inside /app/output/"
                else:
                    py_w = (
                        "import json, os, sys; p, d = sys.argv[1], sys.argv[2]; "
                        "os.makedirs(os.path.dirname(p), exist_ok=True); "
                        "tmp = p + '.tmp'; "
                        "open(tmp, 'w', encoding='utf-8').write(json.dumps(json.loads(d), ensure_ascii=False, indent=2)); "
                        "os.replace(tmp, p); print('Wrote', p)"
                    )
                    w_res = await environment.exec(
                        f"python3 -c {shlex.quote(py_w)} {shlex.quote(out_path)} {shlex.quote(json.dumps(data_obj, ensure_ascii=False))}",
                        timeout_sec=10,
                    )
                    obs_text = (w_res.stdout or w_res.stderr or "").strip()
                messages.append({"role": "tool", "tool_call_id": cid, "content": obs_text})
                observations.append((cid, obs_text))

            elif name == "finish":
                ok_out, vmsg = await verify_expected_outputs(environment, recon.expected_outputs)
                if ok_out:
                    obs_text = f"Verified outputs OK:\n{vmsg}"
                    messages.append({"role": "tool", "tool_call_id": cid, "content": obs_text})
                    observations.append((cid, obs_text))
                    finished = True
                else:
                    obs_text = f"CANNOT FINISH YET:\n{vmsg}"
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
            tool_calls=result.tool_calls,
            observations=observations,
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            cached_tokens=result.cached_tokens,
        )

        if finished:
            break

        if need_snap:
            # Detect repeated identical action loop
            sig = json.dumps([(tc["name"], tc["arguments"]) for tc in result.tool_calls], sort_keys=True)
            recent_actions.append(sig)
            stuck_note = ""
            if len(recent_actions) >= 2 and recent_actions[-1] == recent_actions[-2]:
                escalate_next = True
                stuck_note = (
                    "\n[CẢNH BÁO] Thao tác vừa rồi lặp lại mà màn hình không đổi! "
                    "Hãy kiểm tra xem nút bấm/link thực sự nằm ở đâu (ví dụ nút ở cột Hành động bên phải bảng, "
                    "hoặc cần double_click / cuộn `scroll`) và đổi tọa độ/hành động khác."
                )
            ok_s, s_info, new_b64 = await snap()
            if ok_s and new_b64:
                messages.append(
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": f"Ảnh màn hình sau thao tác ({s_info}):{stuck_note}"},
                            {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{new_b64}"}},
                        ],
                    }
                )
