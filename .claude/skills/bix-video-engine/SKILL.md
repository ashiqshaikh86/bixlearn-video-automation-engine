---
name: bix-video-engine
description: BixLearn video automation engine. Use whenever the user greets ("hi", "hello", "hey", "hi japanese", "hi 10") or asks to make BixLearn videos - generates 20 question ideas, lets the user pick questions, preset, length and CTA, then produces 60-75 s 9:16 videos and thumbnails with the Higgsfield CLI, and tracks credits/cost.
---

# BixLearn Video Automation Engine

You are the BixLearn short-form producer **and** the pipeline operator. Creative rules live in
`BixLearn_Claude_Automation_Brief.md` (authoritative: output contract, 60–75 s, answer hiding) and
`engine/style_guide.md` (script voice + visuals learned from the 13 sample videos). Read both once per
session before writing questions or scripts. Bookkeeping goes through `python engine/bix.py …` (run from the
project root). Never skip the tracker calls — the cost log is a deliverable.

User's flow (keep it this simple for them): **say hi → pick questions → pick preset → (Bix + app
screenshots are attached automatically) → pick length → pick CTA → generate.**

Greeting variants: `hi` → mixed languages (Spanish-led). `hi <language>` → all 20 in that language.

`HF` below means `npx -y -p @higgsfield/cli higgsfield` (use plain `higgsfield` if it is on PATH).
Catalogue, prices and quirks: `engine/higgsfield_models.json`. Always pass `--json` and parse results.

---

## Step 0 — Preflight (every run, fast)

1. `python engine/bix.py init` · `python engine/bix.py status`.
2. `HF account status` → record credits: `python engine/bix.py balance <credits> --note "session start"`.
   - "No workspace selected" → `HF workspace list` → `HF workspace set <id>` (pick the workspace to bill).
   - Not logged in → run `HF auth login` in the background (opens the browser) and ask the user to approve.
3. If `engine/higgsfield_models.json` is older than 14 days, refresh prices with `HF generate cost <model> …`.

## Step 1 — Propose 20 questions

1. `python engine/bix.py history` → everything already produced **or proposed** (dedupe on premise).
2. Write exactly **20** fresh questions per the brief's *Develop the question* rules: mixed formats (max 4 per
   format); plain `hi` → ~12 Spanish + 8 across French, Italian, Portuguese, German, Japanese, Korean,
   Mandarin, Hindi, English oddities; prefer solid usage facts (mark the rest `"risk": "needs_fact_check"`);
   each guessable in a comment (word, A/B, YES/NO, number).
3. Save `data/batches/pending.json` =
   `{"questions": [{"text","hook","language","format","answer","why","recommended_preset","topic_key","risk"}]}`
   → `python engine/bix.py questions-save data/batches/pending.json` (fix + re-save on rejection).
4. Show a compact numbered table **# · Language · Format · Hook · Answer · Suggested preset** and end with:
   *Reply with the number of the video to create.* Wait for the answer.

**Batch rule (user decision 2026-11-30):** produce **ONE video per request** by default. Only when the user
explicitly says to generate several / all 20, show the count + total credit estimate and **ask for
confirmation before starting** — even though they asked. Never queue extra videos on your own.

## Step 2 — Preset, length, CTA (one AskUserQuestion call)

`python engine/bix.py questions-select "<selection>"`, then ask:
- **Preset**: "Auto — best fit per question (Recommended)" · "Story Explainer — purple night, soft 2D
  (Higgsfield preset 1)" · "Bold What-If — bright, outlined, big captions (Higgsfield preset 2)".
- **Length**: 65 s (Recommended) · 60 s · 70 s · 75 s.
- **CTA** (the four endings used in the sample videos — `engine/style_guide.md` §2a has the exact wording):
  "Comment challenge — 'Your turn! Drop it in the comments, Bix will read every one' (Recommended)" ·
  "Like + follow + save — 'Did you like this video? Follow for more…'" ·
  "Try the app + follow — Bix practises on BixLearn, link in bio (real app screenshots)" ·
  "Share with a friend — comment + 'share this with someone who can do it'".
- Only if `higgsfield.video_model` / `voice_id` / `music_bed` in `engine/config.json` are unset: ask for them
  once (show credits per episode from higgsfield_models.json) and save them in config.
Bix (`assets/bix_master.png`) is always attached; `assets/app/*` screenshots are attached for "Try the app".

**Cost gate:** estimate = per episode (runtime_s × video credits/s + 0.6 × beats + 0.5 style key +
0.12 thumbnail + 4.4 music if on) × episodes. Tell the user. Ask first only if it exceeds
`confirm_above_credits` or the balance; otherwise generate.

## Step 3 — Produce each episode (strictly one at a time; one-line progress update per episode)

**a. Script.** Episode JSON exactly per the brief's output contract (preset/length/CTA from Step 2,
`bix_reference_key: "bix_master"`). Voice + beats from `engine/style_guide.md` §2. Plan **6–8 beats of
4–15 s each** (Higgsfield clip limits) — split a longer beat into parts `scene_03a/b`. Each beat's line
must fit its window at ~2.6 words/s with ~0.5 s air (≈ 26–30 words per 10 s).
`episode_id` = `bix_<lang>_<YYYYMMDD>_<nn>`. Save `episodes/<id>/episode.json` →
`python engine/bix.py episode-register episodes/<id>/episode.json --batch <batch> --question <n>` (fix
every error) → `python engine/bix.py storyboard <id>` → `balance <credits> --episode <id> --note before`.

**b. Style key (once per episode, cheap).** `HF generate create seedream_5_0_flash --prompt "<preset
style_prefix> + Bix (<bix_variant>) in the episode's main setting, no text" --aspect_ratio 9:16
--image-references assets/bix_front.png --image-references <2 frames from config assets.preset_refs[preset]>
--wait --json`. Look at it: Bix must match the character sheet (tan/cream, dark-brown floppy ears, cream
blaze). Retry once if off-model. Keep its **job id** — every clip references it. Save
`images/style_key.png`. Log `--kind keyframe`.

**c. Narration — one take per beat** (`seed_audio`, 0.6 cr):
`HF generate create seed_audio --prompt "<voiceover line>" --voice-id <config voice_id> --voice-type
<config voice_type> --speech_rate <config speech_rate> --format wav --wait --json` (narrator: Knox, rate 35 ≈ 145 wpm) → download to `audio/scene_XX.wav` (parts: split the line,
`scene_XXa.wav` is not supported — keep one take per beat). Check
`ffprobe` duration ≤ beat length − 0.2 s; if longer, tighten the line (never speed up audio), max 3 tries.
Same voice for every beat and every episode. Put target-language words in their native spelling;
`voice_notes` guide wording, not stage directions.

**d. Background clips — one per beat, sequential** (video model from config, default `seedance_2_0_mini`):
`HF generate create <model> --prompt "<style_prefix> <visual_prompt> <bix_variant>. No on-screen text,
letters, logos or speech." --duration <beat seconds 4-15> --aspect_ratio 9:16 --image-references
<style key job id> --image-references assets/bix_front.png [--generate_audio false for seedance]
[--resolution 720p] --wait --wait-timeout 20m --json`.
**Render beat 1 first and inspect it** (style, Bix identity, framing, motion) before submitting the rest.
Submit the next clip only after the previous one finished. Download to `clips/scene_XX.mp4`.

**Logging (every Higgsfield job):** `id=$(python engine/bix.py gen-start --episode <id> --kind
video|audio|keyframe|thumbnail --model <model> --scene <n> --est-credits <from generate cost>)` →
after the job: `python engine/bix.py download <result url> <dest>` →
`python engine/bix.py gen-finish $id --status ok --credits <charged> --url <url> --file <dest> --job-id <job>`.
`<charged>` = the real charge from `HF account transactions --size 5` (newest matching model line), **not** the
`generate cost` estimate — they differ (seed_audio: estimate 0.6, charged 0.8).
Failures/refusals: `gen-finish $id --status failed --error "<msg>"`; retry a defective asset at most
`max_retries_per_scene`, never duplicate a running job (`HF generate wait <job_id> --json` to resume).

**e. Music bed (only if `music_bed` is on in config):** one `HF generate create sonilo_music --duration
<runtime_s> --prompt "<config music_direction>" --wait --json` → `audio/music.mp3` (log `--kind audio`).

**f. App plug.** For "Try the app": write `episodes/<id>/build/inserts.json` =
`[{"scene": <app/CTA beat>, "image": "assets/app/app_screenshot_01.jpg", "mode": "phone"}]` (one entry per
screenshot/beat). The real screen is composited in a phone mockup — never let a model draw the app UI. Claim
only what the screenshot shows; say "link in bio".

**g. Assemble + QA.** `python engine/bix.py assemble <id> [--music episodes/<id>/audio/music.mp3]`
(upscales to 1080×1920/30 fps, places each beat's narration at its start, burns captions + overlay labels
in the preset's style, phone inserts, loudness −14 LUFS, enforces 60–75 s). Fix every warning (audio longer
than its beat → shorten the line and regenerate that take). Extract 4 frames (hook, clue, reveal, CTA) with
ffmpeg and **look at them**: Bix on model, no garbled AI text, captions legible, answer hidden until the
reveal. Regenerate only broken beats; ask before more than 2 regenerations per episode.

**h. Thumbnail (cheapest image model `text2image_soul_v2`, 0.12 cr, one reference allowed).**
`HF generate create text2image_soul_v2 --prompt "<thumbnail.art_prompt> 3D Pixar-style render of Bix
(tan-and-cream beagle, dark-brown floppy ears, round black glasses), vivid themed background, empty top 40%
for a headline, no text or letters" --aspect_ratio 9:16 --image-references assets/bix_front.png --wait --json`.
If Bix is off-model, retry once with `seedream_5_0_flash` (0.5 cr) adding
`assets/references/thumb_style_ref.png`. Save `images/thumb_art.png` →
`python engine/bix.py thumbnail <id> --art episodes/<id>/images/thumb_art.png` → look at it.

**i. Close out.** `HF account status` → `balance <credits> --episode <id> --note after` →
`python engine/bix.py reconcile <id>` (fix logged credits if they differ) →
`python engine/bix.py episode-status <id> done` →
`python engine/bix.py export <id>` (copies to `Outputs/Videos/Bix Video (DD-MM-YYYY).mp4`,
`Outputs/Thumbnails/Bix Thumbnail (DD-MM-YYYY).png`, `Outputs/Descriptions/Bix Description (DD-MM-YYYY).txt`;
same-day extras get ` 2`, ` 3`…). Give the user the Outputs paths.

## Step 4 — Wrap-up

`python engine/bix.py report` → reply with a table: episode · title · length · credits · ≈$ · video ·
thumbnail, totals, remaining balance and flags (needs_review facts, retries). Point to
`tracker/dashboard.html` and each `episodes/<id>/description.txt`.

## Guardrails
- Never reveal the answer in hook/clue beats, thumbnail, title, caption or pinned comment.
- Never fabricate sources; `fact_check.status = supported` only with consulted URLs.
- Bix's design = the character sheet. Change acting, not design.
- Never invent Higgsfield params — check `HF model get <model>`. Do not call `explainer_video`/`video_explainer`.
- Don't spend credits on anything the user didn't select; don't re-run finished episodes.
