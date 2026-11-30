#!/usr/bin/env python3
"""BixLearn Video Automation Engine - command line helper.

Claude drives the creative + Higgsfield steps; this CLI does the bookkeeping:
question batches, episode validation, generation/credit tracking, assembly,
thumbnail composition, history (dedupe) and the cost dashboard.

Run `python engine/bix.py -h` for the command list.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import re
import shutil
import sqlite3
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENGINE = ROOT / "engine"
DATA = ROOT / "data"
EPISODES = ROOT / "episodes"
TRACKER = ROOT / "tracker"
DB_PATH = DATA / "engine.db"
CONFIG_PATH = ENGINE / "config.json"
HISTORY_SEED = DATA / "history_seed.json"

FORMATS = {"quiz", "false_friend", "word_puzzle", "ranking", "pronunciation", "mini_story", "everyday_phrase"}
BEATS = {"hook", "setup", "clue", "guess", "clue_guess", "reveal", "example", "recap", "cta"}
PRESETS = {"story_explainer", "bold_what_if"}
CTA_GOALS = {"comment", "follow", "try_app"}
CAPTION_MODES = {"english_with_target_gloss", "bilingual"}
TOP_KEYS = {"episode_id", "language", "format", "question", "fact_check", "video", "thumbnail",
            "description", "history_record", "flags"}
GEN_KINDS = {"video", "image", "thumbnail", "audio", "keyframe", "upscale", "other"}


# ----------------------------------------------------------------------------- utils
def now() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def load_config() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def save_config(cfg: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def read_json(path: str | Path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path: str | Path, obj) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def die(msg: str, code: int = 1):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def out(obj) -> None:
    """Print JSON (machine-readable for Claude)."""
    print(json.dumps(obj, indent=2, ensure_ascii=False))


# ----------------------------------------------------------------------------- db
SCHEMA = """
CREATE TABLE IF NOT EXISTS batches (
  id TEXT PRIMARY KEY, created_at TEXT, language TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS questions (
  batch_id TEXT, idx INTEGER, data TEXT, selected INTEGER DEFAULT 0, episode_id TEXT,
  PRIMARY KEY (batch_id, idx)
);
CREATE TABLE IF NOT EXISTS episodes (
  id TEXT PRIMARY KEY, batch_id TEXT, question_idx INTEGER, language TEXT, format TEXT,
  preset_key TEXT, runtime_s INTEGER, title TEXT, status TEXT, dir TEXT,
  final_video TEXT, final_duration_s REAL, thumbnail TEXT, created_at TEXT, updated_at TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS generations (
  id INTEGER PRIMARY KEY AUTOINCREMENT, episode_id TEXT, kind TEXT, model TEXT, scene INTEGER,
  prompt TEXT, status TEXT, est_credits REAL, credits REAL, job_id TEXT, output_url TEXT,
  output_file TEXT, started_at TEXT, finished_at TEXT, error TEXT
);
CREATE TABLE IF NOT EXISTS balances (
  id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, credits REAL, episode_id TEXT, note TEXT
);
"""


def db() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def rows(con, sql, params=()):
    return [dict(r) for r in con.execute(sql, params).fetchall()]


# ----------------------------------------------------------------------------- init / status
def cmd_init(a):
    for d in (DATA, EPISODES, TRACKER):
        d.mkdir(parents=True, exist_ok=True)
    db().close()
    print(f"Engine ready. DB: {DB_PATH}")


def cmd_status(a):
    con = db()
    cfg = load_config()
    bal = con.execute("SELECT credits, at FROM balances ORDER BY id DESC LIMIT 1").fetchone()
    tot = con.execute("SELECT COUNT(*) n, COALESCE(SUM(COALESCE(credits, est_credits)),0) c "
                      "FROM generations WHERE status='ok'").fetchone()
    eps = rows(con, "SELECT status, COUNT(*) n FROM episodes GROUP BY status")
    open_batch = con.execute("SELECT id FROM batches ORDER BY created_at DESC LIMIT 1").fetchone()
    usd = cfg["higgsfield"]["usd_per_credit"]
    out({
        "latest_balance": dict(bal) if bal else None,
        "successful_generations": tot["n"],
        "credits_spent": round(tot["c"], 2),
        "est_usd_spent": round(tot["c"] * usd, 2),
        "episodes_by_status": {e["status"]: e["n"] for e in eps},
        "latest_batch": open_batch["id"] if open_batch else None,
        "cheapest_image_model": cfg["higgsfield"].get("image_model_cheapest"),
        "video_model": cfg["higgsfield"].get("video_model"),
    })


def cmd_set_model(a):
    cfg = load_config()
    key = {"image": "image_model_cheapest", "video": "video_model"}[a.kind]
    cfg["higgsfield"][key] = a.model
    if a.usd_per_credit is not None:
        cfg["higgsfield"]["usd_per_credit"] = a.usd_per_credit
    save_config(cfg)
    print(f"Saved {key} = {a.model}")


# ----------------------------------------------------------------------------- history (dedupe)
def history_records(con, limit=None) -> list[dict]:
    recs = []
    if HISTORY_SEED.exists():
        recs.extend(read_json(HISTORY_SEED))
    for e in rows(con, "SELECT dir FROM episodes WHERE status != 'discarded' ORDER BY created_at DESC"):
        p = Path(e["dir"]) / "episode.json"
        if p.exists():
            try:
                hr = read_json(p).get("history_record")
                if hr:
                    recs.append(hr)
            except Exception:
                pass
    # questions proposed in earlier batches (not yet produced) - avoid re-proposing them
    for q in rows(con, "SELECT data FROM questions WHERE episode_id IS NULL"):
        d = json.loads(q["data"])
        recs.append({"topic_key": d.get("topic_key"), "proposed_only": True, "hook": d.get("hook")})
    return recs[:limit] if limit else recs


def cmd_history(a):
    con = db()
    recs = history_records(con)
    if a.produced_only:
        recs = [r for r in recs if not r.get("proposed_only")]
    out(recs)


# ----------------------------------------------------------------------------- questions
Q_REQUIRED = ["text", "hook", "language", "format", "answer", "recommended_preset", "topic_key"]


def cmd_questions_save(a):
    data = read_json(a.file)
    qs = data["questions"] if isinstance(data, dict) else data
    errs = []
    for i, q in enumerate(qs, 1):
        miss = [k for k in Q_REQUIRED if not q.get(k)]
        if miss:
            errs.append(f"Q{i}: missing {miss}")
        if q.get("format") not in FORMATS:
            errs.append(f"Q{i}: bad format {q.get('format')!r}")
        if q.get("recommended_preset") not in PRESETS:
            errs.append(f"Q{i}: bad recommended_preset {q.get('recommended_preset')!r}")
    keys = [q.get("topic_key") for q in qs]
    dupes = {k for k in keys if keys.count(k) > 1}
    if dupes:
        errs.append(f"duplicate topic_key in batch: {sorted(dupes)}")
    con = db()
    seen = {r.get("topic_key") for r in history_records(con) if r.get("topic_key")}
    clash = [k for k in keys if k in seen]
    if clash:
        errs.append(f"topic_key already used in history: {clash}")
    if errs and not a.force:
        die("question batch rejected:\n  " + "\n  ".join(errs))
    bid = "batch_" + dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    con.execute("INSERT INTO batches VALUES (?,?,?,?)",
                (bid, now(), ",".join(sorted({q.get("language", "") for q in qs})), a.notes or ""))
    for i, q in enumerate(qs, 1):
        con.execute("INSERT INTO questions (batch_id, idx, data) VALUES (?,?,?)",
                    (bid, i, json.dumps(q, ensure_ascii=False)))
    con.commit()
    write_json(DATA / "batches" / f"{bid}.json", {"batch_id": bid, "questions": qs})
    print(f"Saved {len(qs)} questions as {bid}")
    if errs:
        print("Warnings (forced):\n  " + "\n  ".join(errs))


def cmd_questions_list(a):
    con = db()
    bid = a.batch or (con.execute("SELECT id FROM batches ORDER BY created_at DESC LIMIT 1").fetchone() or [None])[0]
    if not bid:
        die("no batches yet")
    qs = rows(con, "SELECT idx, data, selected, episode_id FROM questions WHERE batch_id=? ORDER BY idx", (bid,))
    if a.json:
        out({"batch_id": bid, "questions": [dict(json.loads(q["data"]), idx=q["idx"], selected=bool(q["selected"]),
                                              episode_id=q["episode_id"]) for q in qs]})
        return
    print(f"{bid}")
    for q in qs:
        d = json.loads(q["data"])
        mark = "*" if q["selected"] else " "
        print(f"{mark}{q['idx']:>2}. [{d['language']} | {d['format']} | {d['recommended_preset']}] {d['hook']}")


def cmd_questions_select(a):
    con = db()
    bid = a.batch or con.execute("SELECT id FROM batches ORDER BY created_at DESC LIMIT 1").fetchone()[0]
    idxs = parse_selection(a.selection)
    con.execute("UPDATE questions SET selected=0 WHERE batch_id=?", (bid,))
    for i in idxs:
        con.execute("UPDATE questions SET selected=1 WHERE batch_id=? AND idx=?", (bid, i))
    con.commit()
    sel = rows(con, "SELECT idx, data FROM questions WHERE batch_id=? AND selected=1 ORDER BY idx", (bid,))
    out({"batch_id": bid, "selected": [dict(json.loads(s["data"]), idx=s["idx"]) for s in sel]})


def parse_selection(s: str) -> list[int]:
    if s.strip().lower() == "all":
        return list(range(1, 21))
    res = []
    for part in re.split(r"[,\s]+", s.strip()):
        if not part:
            continue
        if "-" in part:
            lo, hi = part.split("-")
            res.extend(range(int(lo), int(hi) + 1))
        else:
            res.append(int(part))
    return sorted(set(res))


# ----------------------------------------------------------------------------- episode validation
def validate_episode(ep: dict) -> tuple[list[str], list[str]]:
    """Return (errors, warnings) against the BixLearn output contract."""
    E, W = [], []
    cfg = load_config()
    lo, hi = cfg["runtime_min_s"], cfg["runtime_max_s"]
    extra = set(ep) - TOP_KEYS
    if extra:
        E.append(f"undocumented top-level keys: {sorted(extra)}")
    for k in TOP_KEYS:
        if k not in ep:
            E.append(f"missing top-level key: {k}")
    if E:
        return E, W
    if ep["format"] not in FORMATS:
        E.append(f"format must be one of {sorted(FORMATS)}")
    q = ep["question"]
    for k in ("text", "hook", "answer", "explanation", "learning_takeaway", "comment_prompt"):
        if not q.get(k):
            E.append(f"question.{k} is empty")
    if "regional_note" not in q:
        E.append("question.regional_note missing (use null)")
    fc = ep["fact_check"]
    if fc.get("status") not in ("supported", "needs_review"):
        E.append("fact_check.status must be supported|needs_review")
    if fc.get("status") == "supported" and not any(c.get("source_urls") for c in fc.get("claims", [])):
        E.append("fact_check.status=supported but no source_urls - use needs_review")
    v = ep["video"]
    rt = v.get("runtime_s")
    if not isinstance(rt, int) or not lo <= rt <= hi:
        E.append(f"video.runtime_s must be a whole number {lo}-{hi} (got {rt!r})")
    if v.get("aspect_ratio") != "9:16":
        E.append("video.aspect_ratio must be 9:16")
    if v.get("preset_key") not in PRESETS:
        E.append(f"video.preset_key must be one of {sorted(PRESETS)}")
    if v.get("caption_mode") not in CAPTION_MODES:
        E.append(f"video.caption_mode must be one of {sorted(CAPTION_MODES)}")
    if not isinstance(v.get("voice_notes"), list):
        E.append("video.voice_notes must be a list of strings")
    if not v.get("master_prompt"):
        E.append("video.master_prompt is empty")
    scenes = v.get("scenes", [])
    if not 6 <= len(scenes) <= 8:
        E.append(f"video.scenes must have 6-8 beats (got {len(scenes)})")
    prev_end = 0
    total_words = 0
    for i, s in enumerate(scenes, 1):
        if s.get("start_s") != prev_end:
            E.append(f"scene {i}: start_s {s.get('start_s')} != previous end {prev_end}")
        if s.get("end_s", 0) <= s.get("start_s", 0):
            E.append(f"scene {i}: end_s must be > start_s")
        prev_end = s.get("end_s")
        for k in ("beat", "voiceover", "visual_prompt"):
            if not s.get(k):
                E.append(f"scene {i}: {k} is empty")
        if not isinstance(s.get("overlay_text"), list):
            E.append(f"scene {i}: overlay_text must be a list")
        if "caption_translation" not in s:
            E.append(f"scene {i}: caption_translation missing (use null)")
        if v.get("caption_mode") == "english_with_target_gloss" and s.get("caption_translation") is not None:
            W.append(f"scene {i}: caption_translation should be null in english_with_target_gloss mode")
        dur = (s.get("end_s") or 0) - (s.get("start_s") or 0)
        words = len(re.findall(r"[\w'’¿¡]+", s.get("voiceover", "")))
        total_words += words
        if dur > 0 and words / dur * 60 > 175:
            W.append(f"scene {i}: {words} words in {dur}s ({words / dur * 60:.0f} wpm) - too fast, aim 130-150")
    if scenes and prev_end != rt:
        E.append(f"final scene end_s {prev_end} != video.runtime_s {rt}")
    if scenes and scenes[0].get("beat") != "hook":
        W.append("first beat is not 'hook'")
    if scenes and scenes[-1].get("beat") != "cta":
        W.append("last beat is not 'cta'")
    if rt and total_words:
        wpm = total_words / rt * 60
        if not 110 <= wpm <= 165:
            W.append(f"overall narration pace {wpm:.0f} wpm (target 130-150)")
    # answer must not appear before the reveal beat
    ans = q.get("answer", "").strip().lower()
    if ans:
        for s in scenes:
            if s.get("beat") == "reveal":
                break
            blob = " ".join([s.get("voiceover", "")] + s.get("overlay_text", [])).lower()
            if ans in blob:
                E.append(f"answer {q['answer']!r} appears before the reveal (beat {s.get('beat')})")
        t = ep["thumbnail"]
        d = ep["description"]
        for label, txt in (("thumbnail.headline", t.get("headline", "")), ("description.title", d.get("title", "")),
                           ("description.caption", d.get("caption", "")),
                           ("description.pinned_comment", d.get("pinned_comment", ""))):
            if ans in txt.lower():
                E.append(f"{label} gives away the answer")
    t = ep["thumbnail"]
    for k in ("headline", "bix_expression_key", "bix_pose_key", "art_prompt", "layout"):
        if not t.get(k):
            E.append(f"thumbnail.{k} is empty")
    hl_words = len(t.get("headline", "").split())
    if not 3 <= hl_words <= 7:
        W.append(f"thumbnail.headline has {hl_words} words (aim 3-7)")
    d = ep["description"]
    for k in ("title", "caption", "pinned_comment"):
        if not d.get(k):
            E.append(f"description.{k} is empty")
    if not 3 <= len(d.get("hashtags", [])) <= 5:
        W.append("description.hashtags should have 3-5 items")
    h = ep["history_record"]
    for k in ("topic_key", "answer_key", "hook_key", "format", "bix_expression_key", "bix_pose_key"):
        if not h.get(k):
            E.append(f"history_record.{k} is empty")
        elif not re.fullmatch(r"[a-z0-9_]+", str(h[k])):
            E.append(f"history_record.{k} must be lowercase snake_case")
    if h.get("bix_expression_key") != t.get("bix_expression_key") or h.get("bix_pose_key") != t.get("bix_pose_key"):
        E.append("thumbnail bix_*_key must equal history_record bix_*_key")
    if not isinstance(ep["flags"], list):
        E.append("flags must be a list")
    return E, W


def cmd_validate(a):
    ep = read_json(a.file)
    E, W = validate_episode(ep)
    out({"valid": not E, "errors": E, "warnings": W})
    sys.exit(0 if not E else 2)


# ----------------------------------------------------------------------------- episodes
def ep_dir(eid: str) -> Path:
    return EPISODES / eid


def cmd_episode_register(a):
    ep = read_json(a.file)
    E, W = validate_episode(ep)
    if E and not a.force:
        out({"registered": False, "errors": E, "warnings": W})
        sys.exit(2)
    eid = ep["episode_id"]
    d = ep_dir(eid)
    for sub in ("clips", "audio", "images", "build"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    if Path(a.file).resolve() != (d / "episode.json").resolve():
        write_json(d / "episode.json", ep)
    con = db()
    existing = con.execute("SELECT id FROM episodes WHERE id=?", (eid,)).fetchone()
    v = ep["video"]
    if existing:
        con.execute("UPDATE episodes SET language=?, format=?, preset_key=?, runtime_s=?, title=?, updated_at=? WHERE id=?",
                    (ep["language"], ep["format"], v["preset_key"], v["runtime_s"], ep["description"]["title"], now(), eid))
    else:
        con.execute("INSERT INTO episodes (id, batch_id, question_idx, language, format, preset_key, runtime_s, title,"
                    " status, dir, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (eid, a.batch, a.question, ep["language"], ep["format"], v["preset_key"], v["runtime_s"],
                     ep["description"]["title"], "scripted", str(d), now(), now()))
    if a.batch and a.question:
        con.execute("UPDATE questions SET episode_id=? WHERE batch_id=? AND idx=?", (eid, a.batch, a.question))
    con.commit()
    write_description(ep, d)
    out({"registered": True, "episode_id": eid, "dir": str(d), "warnings": W, "errors_forced": E})


def write_description(ep: dict, d: Path):
    de = ep["description"]
    txt = (f"TITLE\n{de['title']}\n\nCAPTION\n{de['caption']}\n\n{' '.join(de.get('hashtags', []))}\n\n"
           f"PINNED COMMENT\n{de['pinned_comment']}\n")
    (d / "description.txt").write_text(txt, encoding="utf-8")


def cmd_episode_status(a):
    con = db()
    con.execute("UPDATE episodes SET status=?, updated_at=?, notes=COALESCE(?, notes) WHERE id=?",
                (a.status, now(), a.note, a.episode))
    con.commit()
    print(f"{a.episode} -> {a.status}")


def cmd_episode_list(a):
    con = db()
    eps = rows(con, "SELECT e.id, e.status, e.preset_key, e.runtime_s, e.final_duration_s, e.title, "
                    "COALESCE((SELECT SUM(COALESCE(credits, est_credits)) FROM generations g "
                    "WHERE g.episode_id=e.id AND g.status='ok'),0) AS credits "
                    "FROM episodes e ORDER BY e.created_at DESC")
    out(eps)


# ----------------------------------------------------------------------------- generations / credits
def cmd_gen_start(a):
    if a.kind not in GEN_KINDS:
        die(f"kind must be one of {sorted(GEN_KINDS)}")
    con = db()
    cur = con.execute("INSERT INTO generations (episode_id, kind, model, scene, prompt, status, est_credits, job_id,"
                      " started_at) VALUES (?,?,?,?,?,?,?,?,?)",
                      (a.episode, a.kind, a.model, a.scene, a.prompt, "pending", a.est_credits, a.job_id, now()))
    con.commit()
    print(cur.lastrowid)


def cmd_gen_finish(a):
    con = db()
    row = con.execute("SELECT * FROM generations WHERE id=?", (a.id,)).fetchone()
    if not row:
        die(f"no generation {a.id}")
    con.execute("UPDATE generations SET status=?, credits=COALESCE(?, credits), job_id=COALESCE(?, job_id),"
                " output_url=COALESCE(?, output_url), output_file=COALESCE(?, output_file), error=COALESCE(?, error),"
                " finished_at=? WHERE id=?",
                (a.status, a.credits, a.job_id, a.url, a.file, a.error, now(), a.id))
    con.commit()
    print(f"generation {a.id} -> {a.status}" + (f" ({a.credits} credits)" if a.credits is not None else ""))


def cmd_gen_list(a):
    con = db()
    sql = "SELECT * FROM generations"
    params = ()
    if a.episode:
        sql += " WHERE episode_id=?"
        params = (a.episode,)
    out(rows(con, sql + " ORDER BY id", params))


def cmd_balance(a):
    con = db()
    con.execute("INSERT INTO balances (at, credits, episode_id, note) VALUES (?,?,?,?)",
                (now(), a.credits, a.episode, a.note))
    con.commit()
    cfg = load_config()
    warn = cfg["higgsfield"]["low_balance_warning_credits"]
    msg = f"balance {a.credits} credits recorded"
    if a.credits < warn:
        msg += f"  ** LOW BALANCE (< {warn}) **"
    print(msg)


def cmd_reconcile(a):
    """Compare logged credits with the balance delta around an episode."""
    con = db()
    bals = rows(con, "SELECT * FROM balances WHERE episode_id=? ORDER BY id", (a.episode,))
    logged = con.execute("SELECT COALESCE(SUM(COALESCE(credits, est_credits)),0) FROM generations "
                         "WHERE episode_id=? AND status='ok'", (a.episode,)).fetchone()[0]
    res = {"episode": a.episode, "logged_credits": logged}
    if len(bals) >= 2:
        delta = bals[0]["credits"] - bals[-1]["credits"]
        res.update(balance_before=bals[0]["credits"], balance_after=bals[-1]["credits"], balance_delta=delta,
                   difference=round(delta - logged, 2))
    else:
        res["note"] = "need a balance snapshot before and after the episode (bix.py balance N --episode ID)"
    out(res)


def cmd_download(a):
    dest = Path(a.dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(a.url, headers={"User-Agent": "bix-engine/1.0"})
    with urllib.request.urlopen(req, timeout=300) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f)
    print(f"saved {dest} ({dest.stat().st_size / 1e6:.2f} MB)")


# ----------------------------------------------------------------------------- media commands (lazy import)
def cmd_assemble(a):
    from media import assemble_episode
    res = assemble_episode(ep_dir(a.episode), no_overlays=a.no_overlays, no_captions=a.no_captions,
                           keep_clip_audio=a.keep_clip_audio, music=a.music,
                           align=False if a.no_align else None, burn_text_full=a.burn_text)
    con = db()
    con.execute("UPDATE episodes SET final_video=?, final_duration_s=?, status=?, updated_at=? WHERE id=?",
                (res["final_video"], res["duration_s"], "assembled", now(), a.episode))
    con.commit()
    out(res)
    if not res["duration_ok"]:
        sys.exit(3)


def cmd_retime(a):
    from media import retime_episode
    res = retime_episode(ep_dir(a.episode))
    con = db()
    con.execute("UPDATE episodes SET runtime_s=?, updated_at=? WHERE id=?", (res["runtime_s"], now(), a.episode))
    con.commit()
    out(res)
    if not res["runtime_ok"]:
        sys.exit(3)


def cmd_thumbnail(a):
    from media import compose_thumbnail
    d = ep_dir(a.episode)
    ep = read_json(d / "episode.json")
    res = compose_thumbnail(ep, Path(a.art), d / "thumbnail.png", raw=a.raw)
    con = db()
    con.execute("UPDATE episodes SET thumbnail=?, updated_at=? WHERE id=?", (res, now(), a.episode))
    con.commit()
    print(f"thumbnail -> {res}")


def cmd_tts(a):
    from media import local_tts
    out(local_tts(ep_dir(a.episode), voice=a.voice, rate=a.rate))


def cmd_storyboard(a):
    from media import storyboard
    print(storyboard(ep_dir(a.episode)))


# ----------------------------------------------------------------------------- outputs export
OUTPUTS = ROOT / "Outputs"
OUT_DIRS = {"video": ("Videos", "Bix Video"), "thumbnail": ("Thumbnails", "Bix Thumbnail"),
            "description": ("Descriptions", "Bix Description")}


def cmd_export(a):
    """Copy a finished episode to Outputs/{Videos,Thumbnails,Descriptions} as 'Bix Video (DD-MM-YYYY).mp4' etc.
    A second video on the same day gets ' 2', a third ' 3', … (same suffix across the three folders)."""
    d = ep_dir(a.episode)
    date = a.date or dt.date.today().strftime("%d-%m-%Y")
    index_path = OUTPUTS / "index.json"
    index = read_json(index_path) if index_path.exists() else {}
    srcs = {"video": d / f"{a.episode}.mp4", "thumbnail": d / "thumbnail.png", "description": d / "description.txt"}
    missing = [k for k, p in srcs.items() if not p.exists()]
    if missing:
        die(f"{a.episode}: missing {missing} - finish the episode first")
    for folder, _ in OUT_DIRS.values():
        (OUTPUTS / folder).mkdir(parents=True, exist_ok=True)
    if a.episode in index and not a.date:
        suffix = index[a.episode]["suffix"]
        date = index[a.episode]["date"]
    else:
        n = 1
        while True:
            suffix = "" if n == 1 else f" {n}"
            taken = any(v["date"] == date and v["suffix"] == suffix and k != a.episode for k, v in index.items())
            if not taken:
                break
            n += 1
    written = {}
    for kind, src in srcs.items():
        folder, label = OUT_DIRS[kind]
        dest = OUTPUTS / folder / f"{label} ({date}){suffix}{src.suffix}"
        shutil.copyfile(src, dest)
        written[kind] = str(dest.relative_to(ROOT))
    index[a.episode] = {"date": date, "suffix": suffix, "title": read_json(d / "episode.json")["description"]["title"],
                        "files": written}
    write_json(index_path, index)
    out(written)


# ----------------------------------------------------------------------------- reports
def cmd_report(a):
    from report import build_report
    res = build_report(db(), load_config(), TRACKER)
    if a.json:
        out(res["summary"])
    else:
        s = res["summary"]
        print(f"Episodes: {s['episodes_total']}  (done {s['episodes_done']})")
        print(f"Generations: {s['generations_ok']} ok / {s['generations_failed']} failed")
        print(f"Credits spent: {s['credits_total']}  (~${s['usd_total']})")
        print(f"  video {s['credits_by_kind'].get('video', 0)} | images {s['credits_by_kind'].get('image', 0) + s['credits_by_kind'].get('thumbnail', 0) + s['credits_by_kind'].get('keyframe', 0)} | audio {s['credits_by_kind'].get('audio', 0)}")
        print(f"Avg credits / finished episode: {s['avg_credits_per_done_episode']}")
        if s.get("latest_balance") is not None:
            print(f"Latest balance: {s['latest_balance']} credits")
        print(f"Dashboard: {res['dashboard']}")
        print(f"CSV: {res['csv']}")


# ----------------------------------------------------------------------------- argparse
def main():
    p = argparse.ArgumentParser(prog="bix", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = p.add_subparsers(dest="cmd", required=True)

    sp.add_parser("init", help="create folders + database").set_defaults(fn=cmd_init)
    sp.add_parser("status", help="balance, spend, episode counts").set_defaults(fn=cmd_status)

    s = sp.add_parser("set-model", help="remember the chosen Higgsfield model")
    s.add_argument("kind", choices=["image", "video"])
    s.add_argument("model")
    s.add_argument("--usd-per-credit", type=float)
    s.set_defaults(fn=cmd_set_model)

    s = sp.add_parser("history", help="history records for dedupe (seed + produced + proposed)")
    s.add_argument("--produced-only", action="store_true")
    s.set_defaults(fn=cmd_history)

    s = sp.add_parser("questions-save", help="save a 20-question batch from JSON")
    s.add_argument("file")
    s.add_argument("--notes")
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_questions_save)

    s = sp.add_parser("questions-list", help="show a batch")
    s.add_argument("--batch")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_questions_list)

    s = sp.add_parser("questions-select", help="mark selected questions, e.g. '1,4,7-9' or 'all'")
    s.add_argument("selection")
    s.add_argument("--batch")
    s.set_defaults(fn=cmd_questions_select)

    s = sp.add_parser("validate", help="validate an episode JSON against the brief's contract")
    s.add_argument("file")
    s.set_defaults(fn=cmd_validate)

    s = sp.add_parser("episode-register", help="validate + register an episode, create its folder")
    s.add_argument("file")
    s.add_argument("--batch")
    s.add_argument("--question", type=int)
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_episode_register)

    s = sp.add_parser("episode-status", help="set episode status")
    s.add_argument("episode")
    s.add_argument("status", choices=["scripted", "generating", "assembled", "done", "failed", "discarded"])
    s.add_argument("--note")
    s.set_defaults(fn=cmd_episode_status)

    sp.add_parser("episode-list", help="list episodes with credits").set_defaults(fn=cmd_episode_list)

    s = sp.add_parser("gen-start", help="log a Higgsfield generation request; prints its id")
    s.add_argument("--episode", required=True)
    s.add_argument("--kind", required=True)
    s.add_argument("--model", required=True)
    s.add_argument("--scene", type=int)
    s.add_argument("--prompt")
    s.add_argument("--est-credits", type=float)
    s.add_argument("--job-id")
    s.set_defaults(fn=cmd_gen_start)

    s = sp.add_parser("gen-finish", help="close a generation with result + credits used")
    s.add_argument("id", type=int)
    s.add_argument("--status", required=True, choices=["ok", "failed", "cancelled"])
    s.add_argument("--credits", type=float)
    s.add_argument("--job-id")
    s.add_argument("--url")
    s.add_argument("--file")
    s.add_argument("--error")
    s.set_defaults(fn=cmd_gen_finish)

    s = sp.add_parser("gen-list", help="list generations")
    s.add_argument("--episode")
    s.set_defaults(fn=cmd_gen_list)

    s = sp.add_parser("balance", help="record a Higgsfield credit balance snapshot")
    s.add_argument("credits", type=float)
    s.add_argument("--episode")
    s.add_argument("--note")
    s.set_defaults(fn=cmd_balance)

    s = sp.add_parser("reconcile", help="logged credits vs balance delta for an episode")
    s.add_argument("episode")
    s.set_defaults(fn=cmd_reconcile)

    s = sp.add_parser("download", help="download a generated file")
    s.add_argument("url")
    s.add_argument("dest")
    s.set_defaults(fn=cmd_download)

    s = sp.add_parser("storyboard", help="print per-scene generation plan (durations, prompts, file names)")
    s.add_argument("episode")
    s.set_defaults(fn=cmd_storyboard)

    s = sp.add_parser("tts", help="EMERGENCY ONLY local Windows voice (Higgsfield clips normally carry the voice)")
    s.add_argument("episode")
    s.add_argument("--voice")
    s.add_argument("--rate", type=int, default=0)
    s.set_defaults(fn=cmd_tts)

    s = sp.add_parser("assemble", help="build final 9:16 video from scene clips + voiceover + captions")
    s.add_argument("episode")
    s.add_argument("--no-overlays", action="store_true", help="skip burned overlay_text labels")
    s.add_argument("--no-captions", action="store_true", help="skip burned voiceover captions")
    s.add_argument("--keep-clip-audio", action="store_true", help="mix clip audio under the voiceover")
    s.add_argument("--music", help="optional extra music bed (not needed: Higgsfield clips carry music)")
    s.add_argument("--no-align", action="store_true", help="don't time captions to the transcribed speech")
    s.add_argument("--burn-text", action="store_true",
                   help="one-go render (clips/full.mp4): also burn our captions/labels (off by default - the preset adds its own)")
    s.set_defaults(fn=cmd_assemble)

    s = sp.add_parser("retime", help="set scene timings to the real clip lengths (native-audio clips; run before assemble)")
    s.add_argument("episode")
    s.set_defaults(fn=cmd_retime)

    s = sp.add_parser("thumbnail", help="compose the thumbnail headline over generated art")
    s.add_argument("episode")
    s.add_argument("--art", required=True)
    s.add_argument("--raw", action="store_true", help="art already contains the text; just resize")
    s.set_defaults(fn=cmd_thumbnail)

    s = sp.add_parser("export", help="copy a finished episode to Outputs/ as 'Bix Video (DD-MM-YYYY)' etc.")
    s.add_argument("episode")
    s.add_argument("--date", help="DD-MM-YYYY (default: today)")
    s.set_defaults(fn=cmd_export)

    s = sp.add_parser("report", help="cost/credit report + HTML dashboard + CSV")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_report)

    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    sys.path.insert(0, str(ENGINE))
    main()
