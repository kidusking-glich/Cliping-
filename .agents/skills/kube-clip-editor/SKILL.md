---
name: kube-clip-editor
description: >-
  Edit Kube YouTube clips into rule-compliant 15-60s vertical TikTok and Instagram Reels shorts
  with visible @kubescaled on-screen tag, verbatim animated captions, hook titles, and QA frames.
  Use when editing or exporting clips for the Clip for Kube campaign.
---

# Clip for Kube — Short-Form Editor

Enforces every rule from the **Clip for Kube** campaign guidelines:

1. **Length:** Strictly **15 to 60 seconds** (`--start`/`--end` or `--tighten-pauses`).
2. **Vertical 9:16:** `1080x1920`, 30 fps H.264 + AAC (`screen_share` blur-fill or `talking_head` face-tracked crop).
3. **Mandatory Tag:** Burns **`@kubescaled`** inside the upper safe zone on every clip.
4. **Honest Editing Only:**
   - Captions are generated verbatim from local `faster-whisper` (`small.en`), never altered or fabricated.
   - No AI voice cloning, dubbing, or face swaps.
   - Hook text (`--hook`) must accurately reflect what the clip delivers.
5. **Audio:** Normalized to `-14 LUFS` so Kube's voice is clear and audible.

## Commands

Transcribe a clip to inspect verbatim words & timestamps:
```bash
.venv/bin/python .agents/skills/kube-clip-editor/scripts/kube_clip_pipeline.py transcribe input.mp4
```

Render a 9:16 short (`screen_share` or `talking_head`) with preview QA frames:
```bash
.venv/bin/python .agents/skills/kube-clip-editor/scripts/kube_clip_pipeline.py render \
  input.mp4 rendered/output.mp4 \
  --layout screen_share \
  --hook "WHY ROOFERS PAY $2K/MO FOR THIS" \
  --preview-dir rendered/qa
```

## QA Checklist

After rendering, open the generated `*_start.jpg`, `*_mid.jpg`, and `*_end.jpg` frames to verify:
- `@kubescaled` is clearly readable in the upper safe zone.
- Hook headline (first 4.5s) does not overlap `@kubescaled` or the video frame.
- Word-highlight captions sit cleanly above the bottom 380 px TikTok/Reels UI zone.
- Output duration is between 15.0s and 60.0s.
