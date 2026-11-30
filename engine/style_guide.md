# BixLearn script & style guide (derived from the 13 sample episodes)

Source: transcripts + frame analysis of `Sample videos/Video (17-11-2026).mp4` … `(29-11-2026).mp4`
and the two preset references. Use this **together with** `BixLearn_Claude_Automation_Brief.md`
(the brief wins on any conflict: output contract, runtime 60–75 s, answer-hiding rules).

## 1. What the samples measure

| Metric | Samples | Engine target |
| --- | --- | --- |
| Final runtime | 57.5–75.3 s (median ~67 s) | 60–75 s, whole seconds (default 65) |
| Spoken words | 145–196 words | 140–175 words (≈130–160 wpm) |
| Format | 1080×1920, 30 fps, captions burned in | same |
| Hook length | first line done by 2–3 s | hook beat 0–3/4 s |
| Reveal lands at | 23–38 s | 25–38 s (earlier if the format allows) |

## 2. Script skeleton (the voice that works)

1. **Hook = the question itself (0–3 s).** One line that anyone understands.
   - "What if one Spanish word could mean your wife… and a pair of handcuffs?"
   - "Here's a riddle that breaks most brains."  /  "Can one tiny comma save Grandma's life?"
   - "Here's a challenge that stumps most English learners."
2. **Dismissive aside → twist (2–5 s).** "Sounds like a joke. It's not." · "Sounds impossible, right?" ·
   "Simple, right? But in Hindi, one word is never enough."
3. **Meet Bix + concrete scene (5–13 s).** "Meet Bix. He's learning Spanish, and today he's on a case."
   Then a vivid, filmable picture: "Picture a double wedding in Madrid…" / "Imagine you're in Madrid. You show
   your Spanish friend a photo of your baby nephew…" Bix *does* something (sniffs letters, carries firewood,
   stares at the alphabet all morning).
4. **Clue + guess window (13–25 s).** "Here's your hint. It starts with E. It has seven letters."
   "Pause the video if you want to solve it yourself." Countdown: "Ready? Three… two… one."
5. **Reveal (≈25–38 s).** "Here comes the big reveal." / "The answer is…" — say the target-language word
   clearly, then the meaning, then *why* (mechanism or origin in plain English, hedged if uncertain).
6. **Example / extension (38–52 s).** One real, everyday sentence or a second case
   ("And there are more: sky, fly, shy."). Teach, don't re-suspense.
7. **Payoff line + Bix reaction (52–59 s).** A quotable one-liner:
   "To truly listen, you have to be silent first." · "Hindi doesn't just name your family. It maps it." ·
   "Every silent letter is a tiny fossil of someone showing off." Then "Bix is officially impressed / mind-blown."
8. **CTA (last 5–8 s)** — see §2a for the four CTA styles the samples use.

## 2a. CTA catalogue (exact endings from the 13 samples)

| CTA option (Step 2 menu) | `cta_goal` | Used in samples | Spoken pattern (from the videos) | On-screen (from the frames) |
| --- | --- | --- | --- | --- |
| **Comment challenge** (default) | comment | 18, 19, 21, 22, 23, 24, 27 (7 of 13) | "Now it's your turn. Know another Spanish word with two wild meanings? Drop it in the comments and Bix will read every single one." · "Comment more English words without A, E, I, O, U. Let's see how many we can find." · "Know another sentence where one comma changes everything? Drop it in the comments and let's save some more grandmas together." · "Know another word with a secret meaning? Drop it in the comments and we'll dig into it next." | **"Your turn!"** title card + an "Add a comment…" box / "Comment below ↓" pill / "¡Comenta!" speech bubble; Bix waving |
| **Like + follow + save** | follow | 17, 20, 25, 26, 28 | "Did you like this video? Follow the page for more, or you'll never see info like this again — and save this reel for later." | Stacked buttons **♥ Liked this video?** / **Follow for more** / **Save this reel**; bold preset: "DID YOU LIKE IT?" with **♥ YES** + **FOLLOW** buttons |
| **Try the app (+ follow)** | try_app | 17, 29 | "That's why Bix practises with BixLearn — the app that turns any new language into a game, one little unit at a time. Download BixLearn and train your ear." · "Want to catch surprises like this before they catch you? Learn Spanish with Bix on the BixLearn app. Bix makes it fun." (17 then adds the follow line) | Real app screen in a phone mockup with a "Bix Learn" label (engine: `build/inserts.json`), then the follow buttons. Wording: **link in bio**. |
| **Share with a friend** | comment | 19 | "Can you comment another anagram pair? Drop it below and share this video with someone who you think can do it. Bix will be waiting." | "Your turn…?" card + share/comment prompt |

Rules: the comment question must be **specific and easy** (a word, A/B, YES/NO, "another example of X");
"Bix will read every single one" / "we'll dig into it next" are the signature closers. App plug ≈ 5 s and
only claims what the screenshots show (a game-like course, units, Bix) — never prices, offers or features
not visible. Play Store (for description/bio only, no tracking params):
https://play.google.com/store/apps/details?id=com.divineworld.bixlearn

**Voice rules:** second person ("you"), short sentences, present tense, contractions, one joke max per beat,
no stage directions in spoken lines, spell the target word the way it should be *said* in `voice_notes`.

## 3. Visual language per preset (what the frames show)

### story_explainer (purple night) — `Higgsfield preset 1.mp4`, samples 17–25 Nov (most)
- Deep indigo/violet starfield background; cosy room with window, city skyline, moon; pink round rug under Bix.
- Captions: **white bold sans, sentence case, top of frame**, 3–5 words at a time, current word highlighted pink.
- Label chips: small rounded pink / teal / orange tags ("Learning: Mandarin", "HINT", "Boda = wedding").
- Word tiles: purple rounded letter tiles; the answer pops on a pink/purple sunburst with confetti.
- Diagrams: pitch graphs, cards side by side (ring vs handcuffs), timeline chips.
- End: Bix waving + stacked buttons "♥ Liked this video?", "Follow for more", "Save this reel" or a
  "Your turn!" card with an "Add a comment…" box.

### bold_what_if (saturated outlined) — `Higgsfield preset 2.mp4`, samples 25–29 Nov
- Sky blue + clouds, red/yellow/blue **sunburst** backgrounds for big beats, navy starry panels for diagrams.
- Thick black outlines everywhere; chunky ALL-CAPS captions **lower-middle**, 1–3 words, key word in yellow.
- Top headline cards in yellow outlined type ("WHAT IF…", "BIG MISTAKE.", "THE BIG REVEAL").
- Comparison cards, timelines (dated pills), letter tiles with red X / green tick, YES/NO buttons at the end.

### Bix (both presets) — identity reference `assets/bix_master.png` (official character sheet)
Tan-and-cream beagle puppy, cream face blaze + belly + paws, **dark-brown floppy ears**, big glossy black eyes,
small dark-brown nose, pink tongue when happy, short tan tail with cream tip, chibi proportions. In videos he is
2D (outlined in bold_what_if); a red collar with a gold tag appears in some episodes — optional, keep it
consistent within one episode. Expressions available on the sheet: happy, wink, excited, curious, sad,
angry, surprised. **Change his acting, never his design.**

## 4. Thumbnails (13 samples)

- 9:16 cover, **3D Pixar-style Bix** (glossy fur, **round black glasses**), costume/props tied to the topic
  (chef apron, tuxedo, lab coat, hiking backpack, newsboy cap…), exaggerated expression (side-eye, shock,
  shh-finger, face-palm, heart hands).
- Top: small "BIX LEARN" kicker → **huge 2–3 line headline** in gold/cream 3D lettering with dark outline →
  optional cream sub-pill ("ONE SPANISH WORD", "IN MANDARIN") → optional sticker at bottom ("GUESS IT!",
  "KNOW IT?", "CAN YOU DO IT?").
- Background: rich, saturated, themed scene (velvet split pink/navy, canyon sunset, castle, perfume lab).
- One central idea + 1–2 hero props (rings vs handcuffs, horse, magic hat with "?").
- Engine approach: generate the **art only** with the cheapest Higgsfield image model (no words), then
  `bix.py thumbnail` typesets kicker/headline/pill/sticker so spelling and accents are always exact.
  Optional extra keys inside `thumbnail`: `subline`, `sticker`.

## 5. Topics already used (never re-propose unless the user seeds them)
See `data/history_seed.json` — Mandarin mā/mǎ tones, words without AEIOU, LISTEN→SILENT, whistled languages,
comma saves Grandma, Spanish esposas, origin of OK, silent B in DEBT, Hindi Dadi/Nani, old meaning of NICE,
SEVEN→EVEN / SIX→IX, SCENT/CENT/SENT, ¡Qué mono!
