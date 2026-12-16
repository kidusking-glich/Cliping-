<!-- BEGIN agents-video-editing-skills (managed) -->
## Video editing skills

For any video creation or editing task, start with `video-editing-router`, then read the
matching skill file below before acting. Probe inputs first, never overwrite sources, and
run `video-qa` before delivering.

| Skill | Use when | File |
|---|---|---|
| `audio-mixing` | Mix voiceover, background music and sound effects for video - ducking music under speech, fades, loudness normalization (LUFS), noise... | `.agents/skills/audio-mixing/SKILL.md` |
| `captions-subtitles` | Create, edit, translate and burn in captions and subtitles - transcribe speech with Whisper, write SRT/VTT/ASS files, style them, and... | `.agents/skills/captions-subtitles/SKILL.md` |
| `ffmpeg-essentials` | Core FFmpeg and ffprobe recipes for trimming, joining, converting, resizing, compressing, speed changes, fades, audio extraction and GIF... | `.agents/skills/ffmpeg-essentials/SKILL.md` |
| `motion-design-craft` | Motion design rules for programmatic and edited video - durations, easing, springs, staggering, read time for on-screen text, beat... | `.agents/skills/motion-design-craft/SKILL.md` |
| `moviepy-python-video` | Compose and edit video in pure Python with moviepy 2.x - overlay text, lower thirds and captions on footage, cut and join clips, add... | `.agents/skills/moviepy-python-video/SKILL.md` |
| `platform-export` | Export a finished master video for YouTube, YouTube Shorts, X/Twitter, LinkedIn, Instagram, TikTok, or website embeds with correct... | `.agents/skills/platform-export/SKILL.md` |
| `remotion-programmatic-video` | Build videos as React code with Remotion - compositions, sequences, springs, interpolation, audio sync, data-driven props, studio... | `.agents/skills/remotion-programmatic-video/SKILL.md` |
| `screen-recording-demos` | Record clean product and web app demos - scripted browser recording with Playwright, cursor and zoom polish, speed ramps, trimming dead... | `.agents/skills/screen-recording-demos/SKILL.md` |
| `thumbnails` | Create video thumbnails, cover images, contact sheets and poster frames - extract the best frame with FFmpeg, composite text and logo,... | `.agents/skills/thumbnails/SKILL.md` |
| `vertical-shorts` | Turn video into 9:16 vertical clips for YouTube Shorts, Instagram Reels and TikTok - smart reframing, blurred-background fill, safe... | `.agents/skills/vertical-shorts/SKILL.md` |
| `video-editing-router` | Entry point for any video creation or editing request. Use first when the user wants to make, edit, cut, caption, dub, resize, export,... | `.agents/skills/video-editing-router/SKILL.md` |
| `video-planning` | Plan a video before building it - brief, script, scene list, voiceover timing, asset checklist. Use when starting a new video from an... | `.agents/skills/video-planning/SKILL.md` |
| `video-qa` | Quality-check a rendered video before delivery - probe resolution, fps, duration, codecs, loudness and clipping, detect black frames and... | `.agents/skills/video-qa/SKILL.md` |
| `voiceover-tts` | Generate and time narration with text-to-speech (ElevenLabs, OpenAI TTS, Kokoro, Piper) or prepare a recorded voice - script prep,... | `.agents/skills/voiceover-tts/SKILL.md` |

<!-- END agents-video-editing-skills (managed) -->
