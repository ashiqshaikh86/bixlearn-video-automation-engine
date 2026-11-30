# BixLearn Video Automation Engine

An AI production pipeline that turns a one-word prompt — **`hi`** — into finished, ready-to-post
**60–75 second vertical (9:16) language-learning videos**, thumbnails and post captions for the
BixLearn app, with every credit spent tracked.

It runs inside [Claude Code](https://claude.com/claude-code): Claude acts as the writer, producer and
QA reviewer, generates all media through the [Higgsfield](https://higgsfield.ai) CLI, and a small Python
toolkit handles validation, editing (ffmpeg), thumbnail typesetting and cost accounting.

<p align="center">
  <img src="Outputs/Thumbnails/Bix%20Thumbnail%20%2830-11-2026%29.png" width="300" alt="Example thumbnail: Bix panicking at a dinner party under the headline 'This word gets you congratulated?!'">
</p>

*First episode: "The Spanish Word That Got Bix Congratulated" — 68 s, 1080×1920, 78.97 Higgsfield credits.*

---

## What it does

```
you:     hi
engine:  20 fresh quiz ideas (Spanish-led, plus French, Italian, German, Japanese, Korean, Mandarin, Hindi…)
you:     1
engine:  preset? length? call-to-action?
you:     Bold What-If · 65 s · Comment challenge
engine:  script → style key → narration → animated scenes → music → edit → QA → thumbnail → cost report
         → Outputs/Videos/Bix Video (30-11-2026).mp4
           Outputs/Thumbnails/Bix Thumbnail (30-11-2026).png
           Outputs/Descriptions/Bix Description (30-11-2026).txt
```

- **20 question ideas per run**, deduplicated against every topic already produced or proposed.
- **Scripts in the house style**, learned from 13 reference episodes: hook question → "Meet Bix" → concrete
  scene → clue + countdown → reveal → real example → payoff line → call to action.
- **Two visual presets** — *Story Explainer* (purple night, soft 2D) and *Bold What-If* (saturated,
  thick outlines, big captions).
- **Consistent mascot** — every generation is anchored to the official Bix character sheet and a per-episode
  style key image.
- **Real voice + music** — one narrator (Higgsfield `seed_audio`) and an instrumental bed (`sonilo_music`).
- **Accurate on-screen text** — captions, labels, accents (*vergüenza*) and the app screenshot are composited
  locally, never drawn by the image model.
- **QA built in** — script contract validation, timing checks, answer-hiding checks, frame review, loudness
  normalisation (−14 LUFS) and a hard 60–75 s runtime gate.
- **Cost tracking** — every Higgsfield job is logged with its *actual* charge (read from the account's
  transactions, not the estimate) and reconciled against the balance; HTML dashboard + CSV export.
- **One video per request** by default; batch runs require explicit confirmation.

## How it works

```mermaid
flowchart LR
    A[hi] --> B[20 questions<br/>deduped]
    B --> C[pick question,<br/>preset, length, CTA]
    C --> D[Episode script JSON<br/>validated]
    D --> E[Style key image<br/>seedream_5_0_flash]
    E --> F[Narration per beat<br/>seed_audio]
    F --> G[Scene clips 4–15 s<br/>seedance_2_0_mini]
    G --> H[Music bed<br/>sonilo_music]
    H --> I[Assemble<br/>ffmpeg + captions]
    I --> J[QA frames]
    J --> K[Thumbnail<br/>cheapest image model + typesetting]
    K --> L[Reconcile credits<br/>export to Outputs/]
```

Higgsfield renders **one job at a time**, so clips are generated sequentially. The first scene of each
episode is inspected before the rest are submitted. Scenes are re-timed to the real narration length
instead of re-recording, and only defective scenes are ever regenerated.

## Requirements

| Tool | Why |
| --- | --- |
| [Claude Code](https://claude.com/claude-code) (CLI or VS Code extension) | Runs the engine (`.claude/skills/bix-video-engine`) |
| A [Higgsfield](https://higgsfield.ai) account with credits | All image, video, voice and music generation |
| Node.js 18+ | Runs the Higgsfield CLI via `npx` |
| Python 3.10+ and `pip install -r requirements.txt` | Engine toolkit (Pillow) |
| [ffmpeg](https://ffmpeg.org) 8+ with `libass` and the `whisper` filter | Editing, captions, transcription checks |

## Setup

```bash
# 1. Python dependencies
pip install -r requirements.txt

# 2. Higgsfield CLI — sign in once (opens the browser), choose the workspace to bill
npx -y -p @higgsfield/cli higgsfield auth login
npx -y -p @higgsfield/cli higgsfield workspace list
npx -y -p @higgsfield/cli higgsfield workspace set <workspace_id>

# 3. Optional: Higgsfield's companion skills for Claude Code
npx skills add higgsfield-ai/skills

# 4. Speech model for the local narration/caption checks (148 MB, not stored in git)
curl -L -o engine/models/ggml-base.en.bin \
  https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.en.bin

# 5. Initialise the tracker
python engine/bix.py init
```

Then edit `engine/config.json`:
- `higgsfield.usd_per_credit` — your plan's price per credit, for the dollar figures in reports.
- `higgsfield.voice_id` / `speech_rate` — the narrator voice. The current voice is Knox at rate 35, about 145 wpm.
- `higgsfield.video_model` and `music_bed` — the video model and whether to add music.

## Usage

Open the folder in Claude Code and type **`hi`** (or `hi japanese` for 20 ideas in one language).
Claude walks you through the choices and produces the video.

| You choose | Options |
| --- | --- |
| Question | 1 of the 20 proposed |
| Preset | Auto · Story Explainer · Bold What-If |
| Length | 60 · 65 · 70 · 75 s |
| Call to action | Comment challenge · Like + follow + save · Try the app (real screenshot, "link in bio") · Share with a friend |

The four call-to-action styles and their exact wording come from the reference episodes —
see [`engine/style_guide.md`](engine/style_guide.md#2a-cta-catalogue-exact-endings-from-the-13-samples).

### Outputs

```
Outputs/
├── Videos/        Bix Video (30-11-2026).mp4          1080×1920, 30 fps, AAC, −14 LUFS
├── Thumbnails/    Bix Thumbnail (30-11-2026).png      9:16 cover with typeset headline
└── Descriptions/  Bix Description (30-11-2026).txt    title, caption, hashtags, pinned comment
```

A second video on the same day is saved as `Bix Video (30-11-2026) 2.mp4`, and so on. Working files
(script JSON, clips, narration takes, build files) stay in `episodes/<episode_id>/`.

### Cost tracking

```bash
python engine/bix.py report      # totals + tracker/dashboard.html + CSVs
python engine/bix.py status      # balance, spend, episode counts
python engine/bix.py reconcile <episode_id>   # logged credits vs. balance change
```

Typical cost of a 65–70 s episode with the default models:

| Item | Model | Credits |
| --- | --- | --- |
| Animated scenes | `seedance_2_0_mini` (1 credit/s) | ~65–70 |
| Narration, 7 takes | `seed_audio` (0.8 each) | ~5.6 |
| Music bed | `sonilo_music` | ~4.3 |
| Style key + thumbnail | `seedream_5_0_flash` / `text2image_soul_v2` | ~0.6–1.1 |
| **Total** | | **~76–81** |

Prices are recorded in [`engine/higgsfield_models.json`](engine/higgsfield_models.json); the cost estimator and
real charges can differ, which is why the engine logs real charges.

## Project structure

```
.
├── CLAUDE.md                          # tells Claude Code to start the engine on "hi"
├── .claude/skills/bix-video-engine/   # the step-by-step production workflow
├── BixLearn_Claude_Automation_Brief.md# creative brief + JSON output contract
├── engine/
│   ├── bix.py                         # CLI: questions, validation, tracking, assembly, export, reports
│   ├── hf.py                          # runs one Higgsfield job with download + real-charge logging
│   ├── media.py                       # ffmpeg assembly, ASS captions, phone mockup, thumbnails
│   ├── report.py                      # dashboard + CSV
│   ├── config.json                    # defaults, models, voice, app link, asset paths
│   ├── presets.json                   # Story Explainer / Bold What-If look, prompts, caption styles
│   ├── style_guide.md                 # script voice, visuals, CTA catalogue
│   └── higgsfield_models.json         # model catalogue, prices, sampled voices
├── assets/                            # Bix character sheet, app screenshots, style reference frames
├── data/history_seed.json             # topics already published (dedupe)
├── Outputs/                           # finished videos, thumbnails, descriptions
└── .mcp.json                          # optional Higgsfield MCP server (alternative to the CLI)
```

<details>
<summary>Engine CLI reference</summary>

```
python engine/bix.py init | status | history
python engine/bix.py questions-save <file> | questions-list | questions-select "1,4"
python engine/bix.py validate <episode.json> | episode-register <episode.json> | episode-list
python engine/bix.py storyboard <id> | retime <id> | assemble <id> [--music file] | thumbnail <id> --art file
python engine/bix.py gen-start … | gen-finish … | gen-list | balance <credits> | reconcile <id>
python engine/bix.py export <id> [--date DD-MM-YYYY] | report
python engine/hf.py --episode <id> --kind video --model <model> --out <file> -- <higgsfield params>
```
</details>

## Notes

- **Higgsfield's one-click "video explainer"** on the website is not exposed through the CLI. The engine follows
  Higgsfield's own published recipe instead (`higgsfield-faceless-video`, illustrated explainer): style key →
  narration per block → silent background clips → local assembly.
- `higgsfield preset resolve video-explainer` currently fails server-side, so the preset looks are reproduced
  from reference frames in `assets/references/`.
- The cheapest image model (`text2image_soul_v2`) often ignores scene prompts for cartoon thumbnails; the
  engine automatically retries once with `seedream_5_0_flash`.
- Not included in the repository: the reference sample videos, generated episodes and the speech model
  (size), plus local tracker data (account-specific URLs).
- The Bix character, BixLearn brand and app screenshots belong to BixLearn.
