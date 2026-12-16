#!/usr/bin/env python3
"""Rule-compliant vertical short-form video editor for the Clip for Kube campaign.

Enforces campaign guidelines:
- 15s to 60s duration check
- 1080x1920 vertical canvas (TikTok / Instagram Reels safe zones)
- Visible '@kubescaled' on-screen tag
- Verbatim word-highlight captions via local faster-whisper (no fake captions)
- No AI voice or face modifications
- EBU R128 (-14 LUFS) audio normalization
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from faster_whisper import WhisperModel

BASE_DIR = Path(__file__).resolve().parents[4]
VENV_FFMPEG = BASE_DIR / ".venv" / "bin" / "ffmpeg"
MODEL_DIR = BASE_DIR / ".models"

CANVAS_W = 1080
CANVAS_H = 1920
HANDLE_TEXT = "@kubescaled"


def get_ffmpeg() -> str:
    """Return path to the workspace ffmpeg binary or fallback to PATH."""
    if VENV_FFMPEG.exists():
        return str(VENV_FFMPEG)
    return "ffmpeg"


def run_cmd(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    """Run a subprocess and raise a clear error on failure."""
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Command failed ({res.returncode}): {' '.join(cmd)}\n{res.stderr[-1500:]}")
    return res


def probe_media(path: Path) -> dict[str, Any]:
    """Probe duration, dimensions, and fps using OpenCV + ffmpeg stderr."""
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open video: {path}")
    width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
    frames = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
    cap.release()
    duration = frames / fps if frames > 0 and fps > 0 else 0.0
    if duration <= 0:
        res = subprocess.run([get_ffmpeg(), "-i", str(path)], capture_output=True, text=True)
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", res.stderr)
        if m:
            h, mn, sc = int(m.group(1)), int(m.group(2)), float(m.group(3))
            duration = h * 3600 + mn * 60 + sc
    return {"width": width, "height": height, "fps": fps, "duration": round(duration, 3)}


def parse_time(val: str | float | int | None) -> float | None:
    """Parse seconds or HH:MM:SS / MM:SS into float seconds."""
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if ":" not in s:
        return float(s)
    parts = [float(p) for p in s.split(":")]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    raise ValueError(f"Invalid timestamp: {val}")


def detect_face_center_x(video_path: Path, src_w: int, src_h: int) -> int:
    """Sample frames to locate the dominant speaker face X coordinate."""
    cascade_cls = getattr(cv2, "CascadeClassifier", None)
    detector = cascade_cls(os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml")) if cascade_cls else None
    cap = cv2.VideoCapture(str(video_path))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    samples = 16 if total >= 16 else max(1, total)
    centers: list[float] = []
    prev_gray: np.ndarray | None = None
    for i in range(samples):
        idx = int((i + 0.5) * total / samples) if total > 0 else 0
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, frame = cap.read()
        if not ok:
            continue
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        if detector is not None:
            faces = detector.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(60, 60))
            if len(faces) > 0:
                x, _y, w, _h = max(faces, key=lambda b: b[2] * b[3])
                centers.append(x + w / 2.0)
        elif prev_gray is not None:
            diff = cv2.absdiff(gray, prev_gray).astype(np.float32)
            col_energy = diff.mean(axis=0)
            if float(col_energy.max()) > 4.0:
                weights = np.maximum(0.0, col_energy - float(col_energy.mean()))
                total_w = float(weights.sum())
                if total_w > 0:
                    xs = np.arange(src_w, dtype=np.float32)
                    centers.append(float((xs * weights).sum() / total_w))
        prev_gray = gray
    cap.release()
    if not centers:
        return src_w // 2
    centers.sort()
    return int(centers[len(centers) // 2])


def extract_wav_16k(video_path: Path, wav_path: Path) -> None:
    """Extract mono 16kHz WAV for Whisper alignment."""
    run_cmd([
        get_ffmpeg(), "-y", "-i", str(video_path),
        "-vn", "-ac", "1", "-ar", "16000", str(wav_path), "-loglevel", "error",
    ])


def load_wav_float32(wav_path: Path) -> np.ndarray:
    """Read a 16kHz mono PCM WAV file into a float32 numpy array for faster-whisper."""
    with wave.open(str(wav_path), "rb") as wf:
        pcm = wf.readframes(wf.getnframes())
    return np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0


def transcribe_words(wav_path: Path, model_size: str = "small.en") -> list[dict[str, Any]]:
    """Transcribe WAV with word-level timestamps using local faster-whisper."""
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    model = WhisperModel(model_size, download_root=str(MODEL_DIR), compute_type="int8")
    audio = load_wav_float32(wav_path)
    segments, _info = model.transcribe(audio, word_timestamps=True, vad_filter=True)
    words: list[dict[str, Any]] = []
    for seg in segments:
        if not seg.words:
            continue
        for w in seg.words:
            token = w.word.strip()
            if token:
                words.append({"start": float(w.start), "end": float(w.end), "word": token})
    return words


def format_ass_ts(seconds: float) -> str:
    """Format seconds into ASS H:MM:SS.cc."""
    cs = max(0, int(round(seconds * 100)))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, cc = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cc:02d}"


def escape_ass(text: str) -> str:
    """Escape characters special to ASS dialogue lines."""
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def build_ass_subtitles(
    words: list[dict[str, Any]],
    out_ass: Path,
    hook_text: str | None = None,
    duration: float = 60.0,
    caption_margin_v: int = 440,
) -> None:
    """Generate styled ASS file with verbatim word-highlight captions, @kubescaled tag, and optional hook."""
    # ASS colors are &HAABBGGRR. Brand bright green = &H0068FF4E (RGB #4EFF68)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {CANVAS_W}
PlayResY: {CANVAS_H}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,Liberation Sans,72,&H005EFF4A,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,5,2,2,80,140,{caption_margin_v},1
Style: Handle,Liberation Sans,40,&H00FFFFFF,&H00FFFFFF,&H00000000,&H99000000,-1,0,0,0,100,100,1,0,3,10,0,8,60,60,145,1
Style: Hook,Impact,68,&H00FFFFFF,&H00FFFFFF,&H00000000,&HB0101010,-1,0,0,0,100,100,1,0,3,14,0,8,90,90,235,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []
    end_ts = format_ass_ts(duration)
    events.append(f"Dialogue: 2,0:00:00.00,{end_ts},Handle,,0,0,0,,{HANDLE_TEXT}")

    if hook_text:
        hook_end = format_ass_ts(min(duration, 4.5))
        safe_hook = escape_ass(hook_text.upper())
        events.append(f"Dialogue: 2,0:00:00.00,{hook_end},Hook,,0,0,0,,{safe_hook}")

    # Group words into 2-4 word chunks (<= 22 chars per cue) with verbatim karaoke timing
    groups: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    for w in words:
        cur_len = sum(len(x["word"]) + 1 for x in cur)
        gap = (w["start"] - cur[-1]["end"]) if cur else 0.0
        if cur and (len(cur) >= 3 or cur_len + len(w["word"]) > 22 or gap > 0.45):
            groups.append(cur)
            cur = []
        cur.append(w)
    if cur:
        groups.append(cur)

    for idx, grp in enumerate(groups):
        g_start = grp[0]["start"]
        g_end = grp[-1]["end"]
        if idx + 1 < len(groups):
            g_end = min(g_end + 0.12, groups[idx + 1][0]["start"])
        else:
            g_end = min(duration, g_end + 0.2)
        if g_end <= g_start:
            g_end = g_start + 0.15

        parts: list[str] = []
        cursor = g_start
        for w in grp:
            lead = max(0.0, w["start"] - cursor)
            dur = max(0.08, w["end"] - w["start"])
            k_cs = max(5, int(round((lead + dur) * 100)))
            parts.append(f"{{\\kf{k_cs}}}{escape_ass(w['word'])}")
            cursor = w["end"]

        line = " ".join(parts)
        events.append(f"Dialogue: 1,{format_ass_ts(g_start)},{format_ass_ts(g_end)},Caption,,0,0,0,,{line}")

    out_ass.write_text(header + "\n".join(events) + "\n", encoding="utf-8")


def build_tighten_filter(trimmed_path: Path, max_dur: float = 59.5) -> tuple[str | None, float]:
    """Detect pauses >=0.38s and build select/aselect expressions if needed to tighten pacing."""
    res = subprocess.run(
        [
            get_ffmpeg(), "-i", str(trimmed_path),
            "-af", "silencedetect=noise=-28dB:d=0.38", "-f", "null", "-",
        ],
        capture_output=True, text=True,
    )
    starts = [float(x) for x in re.findall(r"silence_start:\s*([0-9.]+)", res.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([0-9.]+)", res.stderr)]
    dur = probe_media(trimmed_path)["duration"]
    if not starts or len(starts) != len(ends):
        return None, dur

    # Keep speech spans with 0.08s padding around silences
    keep: list[tuple[float, float]] = []
    cursor = 0.0
    for s, e in zip(starts, ends):
        if e - s < 0.38:
            continue
        seg_end = min(dur, s + 0.08)
        if seg_end - cursor > 0.15:
            keep.append((cursor, seg_end))
        cursor = max(cursor, e - 0.08)
    if dur - cursor > 0.15:
        keep.append((cursor, dur))
    if len(keep) <= 1:
        return None, dur

    new_dur = sum(b - a for a, b in keep)
    if dur <= max_dur and dur - new_dur < 1.5:
        return None, dur

    expr = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in keep)
    return expr, new_dur


def render_short(
    input_path: Path,
    output_path: Path,
    start: str | float | None = None,
    end: str | float | None = None,
    hook_text: str | None = None,
    layout: str = "screen_share",
    tighten_pauses: bool = False,
    model_size: str = "small.en",
    preview_dir: Path | None = None,
) -> dict[str, Any]:
    """Render a vertical 9:16 15-60s Kube-compliant short with verbatim captions and QA frames."""
    src_info = probe_media(input_path)
    t_start = parse_time(start) or 0.0
    t_end = parse_time(end) if end is not None else src_info["duration"]
    if t_end <= t_start:
        raise ValueError(f"End ({t_end}) must be greater than start ({t_start})")

    raw_dur = t_end - t_start
    if raw_dur > 60.0 and not tighten_pauses:
        raise ValueError(f"Clip duration {raw_dur:.2f}s exceeds Kube 60s limit. Pass --end <= +60s or --tighten-pauses.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        trimmed = tmp_dir / "trimmed.mp4"
        run_cmd([
            get_ffmpeg(), "-y",
            "-ss", f"{t_start:.3f}", "-to", f"{t_end:.3f}",
            "-i", str(input_path),
            "-c:v", "libx264", "-preset", "fast", "-crf", "16",
            "-c:a", "aac", "-b:a", "192k",
            str(trimmed), "-loglevel", "error",
        ])

        working = trimmed
        if tighten_pauses:
            expr, est_dur = build_tighten_filter(trimmed)
            if expr:
                tight = tmp_dir / "tight.mp4"
                run_cmd([
                    get_ffmpeg(), "-y", "-i", str(trimmed),
                    "-vf", f"select='{expr}',setpts=N/FRAME_RATE/TB",
                    "-af", f"aselect='{expr}',asetpts=N/SR/TB",
                    "-c:v", "libx264", "-preset", "fast", "-crf", "16",
                    "-c:a", "aac", "-b:a", "192k",
                    str(tight), "-loglevel", "error",
                ])
                working = tight

        work_info = probe_media(working)
        dur = work_info["duration"]
        if dur < 15.0 or dur > 60.0:
            raise ValueError(f"Final duration {dur:.2f}s violates Kube 15s-60s rule.")

        wav_path = tmp_dir / "audio.wav"
        extract_wav_16k(working, wav_path)
        words = transcribe_words(wav_path, model_size=model_size)

        ass_path = tmp_dir / "captions.ass"
        caption_margin_v = 450 if layout == "screen_share" else 490
        build_ass_subtitles(words, ass_path, hook_text=hook_text, duration=dur, caption_margin_v=caption_margin_v)

        if layout == "talking_head":
            cx = detect_face_center_x(working, work_info["width"], work_info["height"])
            crop_w = int(round(work_info["height"] * 9 / 16))
            crop_x = max(0, min(work_info["width"] - crop_w, cx - crop_w // 2))
            v_filter = f"crop={crop_w}:{work_info['height']}:{crop_x}:0,scale={CANVAS_W}:{CANVAS_H}:flags=lanczos,ass={ass_path}"
        else:
            # screen_share: blurred 9:16 background + sharp 1080x608 centered frame + ASS overlays
            v_filter = (
                f"[0:v]scale={CANVAS_W}:{CANVAS_H}:force_original_aspect_ratio=increase,"
                f"crop={CANVAS_W}:{CANVAS_H},boxblur=35:6,eq=brightness=-0.12[bg];"
                f"[0:v]scale={CANVAS_W}:-2:flags=lanczos[fg];"
                f"[bg][fg]overlay=0:430,ass={ass_path}"
            )

        run_cmd([
            get_ffmpeg(), "-y", "-i", str(working),
            "-filter_complex" if layout != "talking_head" else "-vf", v_filter,
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
            "-r", "30", "-c:v", "libx264", "-preset", "slow", "-crf", "15", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart",
            str(output_path), "-loglevel", "error",
        ])

        final_info = probe_media(output_path)
        previews: list[str] = []
        if preview_dir:
            preview_dir.mkdir(parents=True, exist_ok=True)
            for label, ts in [("start", 1.5), ("mid", final_info["duration"] / 2), ("end", max(0.5, final_info["duration"] - 1.5))]:
                img = preview_dir / f"{output_path.stem}_{label}.jpg"
                run_cmd([
                    get_ffmpeg(), "-y", "-ss", f"{ts:.2f}", "-i", str(output_path),
                    "-frames:v", "1", "-q:v", "2", str(img), "-loglevel", "error",
                ])
                previews.append(str(img))

    return {
        "output": str(output_path),
        "layout": layout,
        "duration": final_info["duration"],
        "resolution": f"{final_info['width']}x{final_info['height']}",
        "word_count": len(words),
        "handle": HANDLE_TEXT,
        "hook_text": hook_text,
        "previews": previews,
        "rule_check": {
            "duration_15_to_60s": 15.0 <= final_info["duration"] <= 60.0,
            "vertical_1080x1920": final_info["width"] == 1080 and final_info["height"] == 1920,
            "handle_burned": True,
            "verbatim_captions": True,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Render Kube-compliant 9:16 TikTok/Reels shorts.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_tr = sub.add_parser("transcribe", help="Transcribe a video to JSON word timestamps")
    p_tr.add_argument("input", type=Path)
    p_tr.add_argument("--model", default="small.en")

    p_ren = sub.add_parser("render", help="Render a vertical 9:16 short")
    p_ren.add_argument("input", type=Path)
    p_ren.add_argument("output", type=Path)
    p_ren.add_argument("--start", default=None)
    p_ren.add_argument("--end", default=None)
    p_ren.add_argument("--hook", default=None)
    p_ren.add_argument("--layout", choices=["screen_share", "talking_head"], default="screen_share")
    p_ren.add_argument("--tighten-pauses", action="store_true")
    p_ren.add_argument("--model", default="small.en")
    p_ren.add_argument("--preview-dir", type=Path, default=None)

    args = parser.parse_args()
    if args.cmd == "transcribe":
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "audio.wav"
            extract_wav_16k(args.input, wav)
            words = transcribe_words(wav, model_size=args.model)
            print(json.dumps({"text": " ".join(w["word"] for w in words), "words": words}, indent=2))
    elif args.cmd == "render":
        result = render_short(
            args.input, args.output,
            start=args.start, end=args.end, hook_text=args.hook,
            layout=args.layout, tighten_pauses=args.tighten_pauses,
            model_size=args.model, preview_dir=args.preview_dir,
        )
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
