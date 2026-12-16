---
name: tjr-clip-editor
description: >-
  Edit TJR videos and streams into Reach Clipping campaign-compliant 15-60s vertical shorts
  with zero logos/watermarks, English verbatim captions, stacked reaction framing featuring TJR,
  and positive/funny/memorable-quote hooks. Use when clipping for TJR without affecting Kube.
---

# TJR Reach Campaign — Short-Form Editor

Enforces every rule from **TJR $100,000 Clipping Campaign (Reach)**:

1. **Must feature TJR:** Uses `reaction_stack` (top `1080x960` reacted video + bottom `1080x960` TJR facecam) so TJR is clearly visible in every frame.
2. **NO logos or watermarks:** Zero `@handle` overlays, zero brand logos on screen.
3. **English-only text & captions:** Verbatim local `faster-whisper` (`small.en`) captions centered along the split seam (`MarginV=915`), never fabricated.
4. **Positive / funny / memorable moments only:** Never portray TJR negatively or hate-farm.
5. **No AI-generated content:** Real footage and real audio only (`-14 LUFS` normalized).
6. **Posting rules:** Post on TikTok / Instagram Reels / YouTube Shorts with `#TJR` in the caption, and submit link on Whop Content Rewards within 30 minutes.

## Command

```bash
.venv/bin/python .agents/skills/tjr-clip-editor/scripts/tjr_clip_pipeline.py render \
  creators/tjr/raw/source.mp4 creators/tjr/rendered/clip.mp4 \
  --start 60.0 --end 105.0 --layout reaction_stack \
  --hook "TJR REACTS TO THIS WILD TAKE" \
  --preview-dir creators/tjr/rendered/qa
```
