# BixLearn Video Automation Engine

This folder is a video production engine for **BixLearn** (language-learning app, mascot: Bix the beagle).

## Trigger
When the user's message is a greeting — `hi`, `hello`, `hey`, optionally followed by a language or a
number (`hi japanese`, `hi 5`) — **invoke the `bix-video-engine` skill immediately** and follow it.
Also use it for any request to make, continue or report on BixLearn videos.

## Map
- `BixLearn_Claude_Automation_Brief.md` — creative brief + JSON output contract (authoritative).
- `engine/style_guide.md` — script voice, beat structure, visual + thumbnail style learned from `Sample videos/`.
- `engine/presets.json` — `story_explainer` (Higgsfield preset 1) and `bold_what_if` (Higgsfield preset 2).
- `engine/config.json` — defaults, app link, asset paths, credit→USD rate, chosen Higgsfield models.
- `engine/bix.py` — CLI: questions, validation, generation/credit log, assembly, thumbnails, report.
- `assets/` — `bix_master.png` (official character sheet), `bix_front.png`, `app/` screenshots, `references/`.
- `episodes/<episode_id>/` — episode.json, clips/, audio/, images/, final `<id>.mp4`, `thumbnail.png`, `description.txt`.
- `data/engine.db` — tracker database; `tracker/dashboard.html` + CSVs from `bix.py report`.
- Higgsfield access: `higgsfield` CLI (npm `@higgsfield/cli`, `higgsfield auth login`, skills from
  `higgsfield-ai/skills`) — preferred; fallback `.mcp.json` MCP (`https://mcp.higgsfield.ai/mcp`, `/mcp` to auth).
- Higgsfield renders **one clip at a time**; clips include **voice + music** (no separate TTS/music).

## Rules
- Final videos: 9:16, 1080×1920, whole seconds 60–75. Thumbnails: cheapest Higgsfield image model + local typesetting.
- Log every Higgsfield generation with `bix.py gen-start` / `gen-finish` (credits) — no untracked spend.
- App destination: https://play.google.com/store/apps/details?id=com.divineworld.bixlearn (no tracking params, "link in bio").
