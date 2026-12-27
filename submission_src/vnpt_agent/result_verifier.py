"""Post-execution output & state verification inside the task container."""
from __future__ import annotations

import json
import shlex

from .runtime import TaskEnvironment


async def verify_expected_outputs(
    environment: TaskEnvironment,
    expected_outputs: list[str],
) -> tuple[bool, str]:
    """Verify that expected /app/output files exist, are non-empty, and parse cleanly."""
    if not expected_outputs:
        return True, "No explicit /app/output file required by instruction."

    check_script = r'''
import csv, json, os, sys
paths = json.loads(sys.argv[1])
issues = []
details = []
for p in paths:
    if p.endswith("/"):
        if not os.path.isdir(p) or not os.listdir(p):
            issues.append(f"Directory missing or empty: {p}")
        else:
            details.append(f"Dir OK {p} ({len(os.listdir(p))} items)")
        continue
    if not os.path.isfile(p):
        issues.append(f"Missing file: {p}")
        continue
    sz = os.path.getsize(p)
    if sz == 0:
        issues.append(f"Empty file: {p}")
        continue
    if p.endswith(".json"):
        try:
            obj = json.load(open(p, "r", encoding="utf-8"))
            details.append(f"JSON OK {p} ({sz}B, keys={list(obj.keys())[:10] if isinstance(obj, dict) else type(obj).__name__})")
        except Exception as e:
            issues.append(f"Invalid JSON {p}: {e}")
    elif p.endswith(".csv"):
        try:
            with open(p, "r", encoding="utf-8-sig", newline="") as f:
                rows = list(csv.reader(f))
            details.append(f"CSV OK {p} ({len(rows)} rows, header={rows[0] if rows else []})")
        except Exception as e:
            issues.append(f"Invalid CSV {p}: {e}")
    elif p.endswith(".xlsx"):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(p, data_only=False)
            details.append(f"XLSX OK {p} (sheets={wb.sheetnames})")
        except Exception as e:
            issues.append(f"Invalid XLSX {p}: {e}")
    else:
        details.append(f"File OK {p} ({sz}B)")
print(json.dumps({"ok": len(issues) == 0, "issues": issues, "details": details}, ensure_ascii=False))
'''
    res = await environment.exec(
        f"python3 -c {shlex.quote(check_script)} {shlex.quote(json.dumps(expected_outputs))}",
        timeout_sec=15,
        finalizing=True,
    )
    try:
        data = json.loads((res.stdout or "").strip())
        ok = bool(data.get("ok"))
        msg = "\n".join(data.get("details", []) + data.get("issues", []))
        return ok, msg
    except Exception:
        return False, f"Verifier check failed: {(res.stdout or '')[:400]} {(res.stderr or '')[:400]}"
