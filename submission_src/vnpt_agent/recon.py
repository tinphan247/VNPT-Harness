"""Environment mode detection and zero-token reconnaissance."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from harbor.environments.base import BaseEnvironment

TaskMode = Literal["PLAIN_CLI", "BIZ_WEB", "GUI_HTTP", "GUI_X11"]


@dataclass
class ReconInfo:
    mode: TaskMode
    summary: str
    gui_token: str | None = None
    gui_url: str | None = None
    session_cookie: str | None = None
    expected_outputs: list[str] = field(default_factory=list)
    output_dir_exists: bool = False


def extract_expected_outputs(instruction: str) -> list[str]:
    """Find explicit /app/output/... paths mentioned in the task instruction."""
    found = re.findall(r"/app/output/[A-Za-z0-9_./-]+", instruction)
    seen: list[str] = []
    for p in found:
        p = p.rstrip(".,;:)`'\"")
        if p not in seen:
            seen.append(p)
    return seen


async def detect_mode_and_recon(environment: BaseEnvironment, instruction: str) -> ReconInfo:
    """Detect execution mode BEFORE reading business data, strictly respecting GUI boundaries."""
    expected_outputs = extract_expected_outputs(instruction)

    # Minimal probe: check only interface markers, NOT business files or GUI app internals
    probe_cmd = (
        "echo GUI_TOKEN=$( [ -f /app/.gui_token ] && echo 1 || echo 0 ); "
        "echo X11_SOCK=$( [ -e /tmp/.X11-unix/X99 ] && echo 1 || echo 0 ); "
        "echo SESSION=$( [ -f /app/.session ] && echo 1 || echo 0 ); "
        "echo OUT_DIR=$( [ -d /app/output ] && echo 1 || echo 0 ); "
        "echo DISPLAY_ENV=${DISPLAY:-}"
    )
    res = await environment.exec(probe_cmd, timeout_sec=15)
    out = res.stdout or ""
    flags = dict(re.findall(r"([A-Z0-9_]+)=([^\s;]*)", out))

    has_gui_token = flags.get("GUI_TOKEN") == "1"
    has_x11 = flags.get("X11_SOCK") == "1"
    has_session = flags.get("SESSION") == "1"
    out_exists = flags.get("OUT_DIR") == "1"

    # Decide mode cleanly
    if has_gui_token or "gui.local:8000" in instruction or "/v1/screenshot" in instruction:
        mode: TaskMode = "GUI_HTTP"
    elif has_x11 or "DISPLAY=:99" in instruction or "xdotool" in instruction:
        mode = "GUI_X11"
    elif has_session or "http://" in instruction:
        mode = "BIZ_WEB"
    else:
        mode = "PLAIN_CLI"

    if mode == "GUI_HTTP":
        tok_res = await environment.exec("cat /app/.gui_token 2>/dev/null || true", timeout_sec=10)
        gui_token = (tok_res.stdout or "").strip()
        m_url = re.search(r"http://[A-Za-z0-9_.:-]+:8000", instruction)
        gui_url = m_url.group(0) if m_url else "http://gui.local:8000"
        return ReconInfo(
            mode=mode,
            summary=f"Mode=GUI_HTTP, endpoint={gui_url}, expected_outputs={expected_outputs}",
            gui_token=gui_token,
            gui_url=gui_url,
            expected_outputs=expected_outputs,
            output_dir_exists=out_exists,
        )

    if mode == "GUI_X11":
        # Ensure X11 tools exist and DISPLAY=:99 is ready (no reading app files/DB)
        x_res = await environment.exec(
            "which xdotool import scrot python3 2>&1; ls -la /tmp/.X11-unix/ 2>&1",
            timeout_sec=10,
        )
        return ReconInfo(
            mode=mode,
            summary=f"Mode=GUI_X11 (DISPLAY=:99), expected_outputs={expected_outputs}\n{(x_res.stdout or '').strip()}",
            expected_outputs=expected_outputs,
            output_dir_exists=out_exists,
        )

    # For PLAIN_CLI and BIZ_WEB: safe zero-token workspace recon (including PDF text preview)
    recon_script = r'''
import os, json, subprocess
info = {"cwd": os.getcwd(), "app_tree": [], "session": None, "tools": {}, "pdf_previews": {}}
for root, dirs, files in os.walk("/app"):
    depth = root.count(os.sep) - 1
    if depth > 3:
        continue
    dirs[:] = sorted(d for d in dirs if not d.startswith("."))[:30]
    for fn in sorted(files)[:40]:
        p = os.path.join(root, fn)
        try:
            sz = os.path.getsize(p)
        except OSError:
            sz = -1
        info["app_tree"].append(f"{p} ({sz}B)")
        if fn.lower().endswith(".pdf") and sz < 2_000_000:
            txt = ""
            try:
                r = subprocess.run(["pdftotext", "-layout", p, "-"], capture_output=True, text=True, timeout=8)
                if r.returncode == 0 and r.stdout.strip():
                    txt = r.stdout.strip()
            except Exception:
                pass
            if not txt:
                try:
                    import pypdf
                    reader = pypdf.PdfReader(p)
                    txt = "\n".join((pg.extract_text() or "") for pg in reader.pages[:8]).strip()
                except Exception:
                    pass
            if txt:
                info["pdf_previews"][p] = txt[:4500]
if os.path.isfile("/app/.session"):
    info["session"] = open("/app/.session", "r", encoding="utf-8", errors="replace").read().strip()
for mod in ["openpyxl", "pandas", "pypdf", "fitz", "pdfplumber", "PIL", "requests", "bs4"]:
    try:
        __import__(mod)
        info["tools"][mod] = True
    except ImportError:
        info["tools"][mod] = False
print(json.dumps(info, ensure_ascii=False))
'''
    r_res = await environment.exec(f"python3 -c {json.dumps(recon_script)}", timeout_sec=25)
    raw_json = (r_res.stdout or "").strip()
    session_cookie = None
    try:
        parsed = json.loads(raw_json)
        session_cookie = parsed.get("session")
        tree_str = "\n".join(parsed.get("app_tree", [])[:80])
        tools_str = ", ".join(k for k, v in parsed.get("tools", {}).items() if v)
        pdf_parts = []
        for pp, ptxt in (parsed.get("pdf_previews") or {}).items():
            pdf_parts.append(f"--- PDF {pp} ---\n{ptxt}")
        pdf_section = ("\n\n" + "\n\n".join(pdf_parts)) if pdf_parts else ""
        summary = (
            f"Mode={mode}\n"
            f"Available Python libs: {tools_str}\n"
            f"Session present: {bool(session_cookie)}\n"
            f"Expected outputs: {expected_outputs}\n"
            f"Files under /app:\n{tree_str}{pdf_section}"
        )
    except json.JSONDecodeError:
        summary = f"Mode={mode}\nRaw recon:\n{raw_json[:2000]}"

    return ReconInfo(
        mode=mode,
        summary=summary,
        session_cookie=session_cookie,
        expected_outputs=expected_outputs,
        output_dir_exists=out_exists,
    )
