#!/usr/bin/env python3
"""Run ONE Higgsfield generation with full tracking.

  python engine/hf.py --episode <id> --kind video --model seedance_2_0_mini --scene 1 \
      --out episodes/<id>/clips/scene_01.mp4 -- --prompt "..." --duration 5 --aspect_ratio 9:16 ...

Does: generate cost (estimate) -> bix.py gen-start -> `higgsfield generate create <model> ... --wait --json`
-> download result -> real charge from `account transactions` -> bix.py gen-finish. Prints a JSON summary.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIX = [sys.executable, str(ROOT / "engine" / "bix.py")]


def hf_cmd() -> list[str]:
    exe = shutil.which("higgsfield")
    if exe:
        return [exe]
    cache = Path(os.environ.get("LOCALAPPDATA", "")) / "npm-cache" / "_npx"
    for p in cache.glob("*/node_modules/@higgsfield/cli/vendor/hf.exe"):
        return [str(p)]
    return ["npx", "-y", "-p", "@higgsfield/cli", "higgsfield"]


def run(cmd, check=True, timeout=None) -> subprocess.CompletedProcess:
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT,
                       timeout=timeout)
    if check and p.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd[:4])}… failed: {(p.stderr or p.stdout)[-1500:]}")
    return p


def parse_json(text: str):
    text = text.strip()
    start = min([i for i in (text.find("{"), text.find("[")) if i >= 0], default=-1)
    return json.loads(text[start:]) if start >= 0 else None


def estimate(hf, model, args) -> float | None:
    p = run(hf + ["generate", "cost", model] + args, check=False)
    m = re.search(r"([\d.]+)\s*credits", p.stdout + p.stderr)
    return float(m.group(1)) if m else None


def actual_charge(hf, display_name: str | None, since: dt.datetime) -> float | None:
    for _ in range(6):
        p = run(hf + ["account", "transactions", "--size", "10", "--json"], check=False)
        try:
            items = parse_json(p.stdout)["items"]
        except Exception:
            items = []
        recent = [it for it in items if it.get("action") == "spend" and
                  dt.datetime.fromisoformat(it["created_at"].replace("Z", "+00:00")) >= since - dt.timedelta(seconds=5)]
        named = [it for it in recent if display_name and it.get("display_name") == display_name]
        # transaction names can differ from job names ("Text to Music" vs "Sonilo Music"); jobs run one at a
        # time, so the newest spend since this job started is this job's charge
        pick = named or recent
        if pick:
            return abs(float(pick[0]["credits"]))
        time.sleep(5)
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--episode", required=True)
    ap.add_argument("--kind", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--scene", type=int)
    ap.add_argument("--out", required=True, help="where to save the result file")
    ap.add_argument("--timeout", default="25m")
    ap.add_argument("rest", nargs=argparse.REMAINDER, help="-- then generate params")
    a = ap.parse_args()
    args = a.rest[1:] if a.rest and a.rest[0] == "--" else a.rest
    hf = hf_cmd()

    est = estimate(hf, a.model, args)
    prompt = next((args[i + 1] for i, x in enumerate(args[:-1]) if x == "--prompt"), "")[:300]
    gid = run(BIX + ["gen-start", "--episode", a.episode, "--kind", a.kind, "--model", a.model, "--prompt", prompt]
              + (["--scene", str(a.scene)] if a.scene else []) + (["--est-credits", str(est)] if est else [])
              ).stdout.strip()
    since = dt.datetime.now(dt.timezone.utc)
    p = run(hf + ["generate", "create", a.model] + args + ["--wait", "--wait-timeout", a.timeout, "--json"],
            check=False, timeout=3600)
    try:
        data = parse_json(p.stdout)
        job = data[0] if isinstance(data, list) else data
    except Exception:
        job = None
    if not job or job.get("status") != "completed" or not job.get("result_url"):
        err = (job or {}).get("status") or (p.stderr or p.stdout)[-400:]
        run(BIX + ["gen-finish", gid, "--status", "failed", "--error", str(err)[:400]]
            + (["--job-id", job["id"]] if job and job.get("id") else []), check=False)
        print(json.dumps({"ok": False, "generation": int(gid), "error": str(err)[:800],
                          "job_id": (job or {}).get("id")}, indent=2))
        sys.exit(2)
    url = job["result_url"]
    out = ROOT / a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=600) as r, open(out, "wb") as f:
        shutil.copyfileobj(r, f)
    charged = actual_charge(hf, job.get("display_name"), since)
    credits = charged if charged is not None else est
    run(BIX + ["gen-finish", gid, "--status", "ok", "--job-id", job["id"], "--url", url, "--file", str(out)]
        + (["--credits", str(credits)] if credits is not None else []))
    print(json.dumps({"ok": True, "generation": int(gid), "job_id": job["id"], "file": str(out),
                      "estimate": est, "charged": charged, "url": url}, indent=2))


if __name__ == "__main__":
    main()
