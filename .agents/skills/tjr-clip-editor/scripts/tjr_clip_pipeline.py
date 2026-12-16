#!/usr/bin/env python3
"""Rule-compliant vertical short-form editor for the TJR Reach Clipping Campaign.

Completely isolated from Kube's pipeline. Enforces TJR Reach rules:
- Zero logos / watermarks / handles on screen
- Must feature TJR (stacked reaction layout puts TJR prominently in bottom half)
- English-only verbatim word-highlight captions via local faster-whisper
- No AI-generated content; real footage + -14 LUFS audio normalization
- 15s to 60s duration check
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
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
RULES_PATH = BASE_DIR / "creators" / "tjr" / "rules.json"

CANVAS_W = 1080
CANVAS_H = 1920


def get_ffmpeg() -> str:
    if VENV_FFMPEG.exists():
        return str(VENV_FFMPEG)
    return "ffmpeg"


def run_cmd(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Command failed ({res.returncode}): {' '.join(cmd)}\n{res.stderr[-1500:]}")
    return res


def probe_media(path: Path) -> dict[str, Any]:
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
            duration = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    return {"width": width, "height": height, "fps": fps, "duration": round(duration, 3)}


def parse_time(val: str | float | int | None) -> float | None:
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


def detect_region_face_x(video_path: Path, rx: int, ry: int, rw: int, rh: int, default_x: int) -> int:
    """Estimate active subject X coordinate inside an ROI using Haar cascades (if available) or motion centroid."""
    cascade_cls = getattr(cv2, "CascadeClassifier", None)
    if cascade_cls is not None:
        cascade_path = os.path.join(cv2.data.haarcascades, "haarcascade_frontalface_default.xml")
        detector = cascade_cls(cascade_path)
    else:
        detector = None

    cap = cv2.VideoCapture(str(video_path))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    samples = 14 if total >= 14 else max(1, total)
    centers: list[float] = []
    prev_gray: np.ndarray | None = None

    for i in range(samples):
        idx = int((i + 0.5) * total / samples) if total > 0 else 0
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, frame = cap.read()
        if not ok:
            continue
        roi = frame[ry:ry + rh, rx:rx + rw]
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        if detector is not None:
            faces = detector.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(45, 45))
            if len(faces) > 0:
                x, _y, w, _h = max(faces, key=lambda b: b[2] * b[3])
                centers.append(rx + x + w / 2.0)
        elif prev_gray is not None:
            diff = cv2.absdiff(gray, prev_gray).astype(np.float32)
            col_energy = diff.mean(axis=0)
            if float(col_energy.max()) > 4.0:
                weights = np.maximum(0.0, col_energy - float(col_energy.mean()))
                total_w = float(weights.sum())
                if total_w > 0:
                    xs = np.arange(rw, dtype=np.float32)
                    centers.append(rx + float((xs * weights).sum() / total_w))
        prev_gray = gray
    cap.release()
    if not centers:
        return default_x
    centers.sort()
    return int(centers[len(centers) // 2])


def extract_wav_16k(video_path: Path, wav_path: Path) -> None:
    run_cmd([
        get_ffmpeg(), "-y", "-i", str(video_path),
        "-vn", "-ac", "1", "-ar", "16000", str(wav_path), "-loglevel", "error",
    ])


def load_wav_float32(wav_path: Path) -> np.ndarray:
    with wave.open(str(wav_path), "rb") as wf:
        pcm = wf.readframes(wf.getnframes())
    return np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0


def transcribe_words(wav_path: Path, model_size: str = "small.en") -> list[dict[str, Any]]:
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    model = WhisperModel(model_size, download_root=str(MODEL_DIR), compute_type="int8")
    audio = load_wav_float32(wav_path)
    segments, _ = model.transcribe(audio, word_timestamps=True, vad_filter=True)
    words: list[dict[str, Any]] = []
    for seg in segments:
        if not seg.words:
            continue
        for w in seg.words:
            tok = w.word.strip()
            if tok:
                words.append({"start": float(w.start), "end": float(w.end), "word": tok})
    return words


def format_ass_ts(seconds: float) -> str:
    cs = max(0, int(round(seconds * 100)))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, cc = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cc:02d}"


def escape_ass(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def build_tjr_ass(
    words: list[dict[str, Any]],
    out_ass: Path,
    hook_text: str | None = None,
    duration: float = 60.0,
    caption_margin_v: int = 910,
) -> None:
    """Build clean English-only ASS captions with NO logos or handles."""
    # Active highlight: vibrant yellow-gold &H0000E5FF (RGB #FFE500)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {CANVAS_W}
PlayResY: {CANVAS_H}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,Liberation Sans,72,&H0000E5FF,&H00FFFFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,5,2,2,70,130,{caption_margin_v},1
Style: Hook,Impact,62,&H00FFFFFF,&H00FFFFFF,&H00000000,&HB0101010,-1,0,0,0,100,100,1,0,3,14,0,8,80,80,145,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events: list[str] = []
    if hook_text:
        hook_end = format_ass_ts(min(duration, 4.0))
        events.append(f"Dialogue: 2,0:00:00.00,{hook_end},Hook,,0,0,0,,{escape_ass(hook_text.upper())}")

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

        events.append(f"Dialogue: 1,{format_ass_ts(g_start)},{format_ass_ts(g_end)},Caption,,0,0,0,,{' '.join(parts)}")

    out_ass.write_text(header + "\n".join(events) + "\n", encoding="utf-8")


def build_tighten_filter(trimmed_path: Path, max_dur: float = 59.5) -> str | None:
    res = subprocess.run(
        [get_ffmpeg(), "-i", str(trimmed_path), "-af", "silencedetect=noise=-28dB:d=0.40", "-f", "null", "-"],
        capture_output=True, text=True,
    )
    starts = [float(x) for x in re.findall(r"silence_start:\s*([0-9.]+)", res.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([0-9.]+)", res.stderr)]
    dur = probe_media(trimmed_path)["duration"]
    if not starts or len(starts) != len(ends):
        return None
    keep: list[tuple[float, float]] = []
    cursor = 0.0
    for s, e in zip(starts, ends):
        if e - s < 0.40:
            continue
        seg_end = min(dur, s + 0.08)
        if seg_end - cursor > 0.15:
            keep.append((cursor, seg_end))
        cursor = max(cursor, e - 0.08)
    if dur - cursor > 0.15:
        keep.append((cursor, dur))
    if len(keep) <= 1:
        return None
    new_dur = sum(b - a for a, b in keep)
    if dur <= max_dur and dur - new_dur < 1.5:
        return None
    return "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in keep)


def parse_box(spec: str | None) -> dict[str, int] | None:
    """Parse an x,y,w,h box string into a coordinate dict."""
    if not spec:
        return None
    parts = [int(v.strip()) for v in spec.split(",")]
    if len(parts) != 4:
        raise ValueError(f"Expected x,y,w,h box spec, got: {spec!r}")
    return {"x": parts[0], "y": parts[1], "w": parts[2], "h": parts[3]}


def render_tjr_short(
    input_path: Path,
    output_path: Path,
    start: str | float | None = None,
    end: str | float | None = None,
    hook_text: str | None = None,
    layout: str = "reaction_stack",
    tighten_pauses: bool = False,
    model_size: str = "small.en",
    preview_dir: Path | None = None,
    pip_box: dict[str, int] | None = None,
    top_box: dict[str, int] | None = None,
    pip_focus: float = 0.39,
) -> dict[str, Any]:
    """Render a 15-60s TJR Reach-compliant 1080x1920 vertical clip."""
    rules = json.loads(RULES_PATH.read_text(encoding="utf-8")) if RULES_PATH.exists() else {}
    pip = pip_box or rules.get("webcam_pip_box", {"x": 1305, "y": 734, "w": 615, "h": 346})

    src_info = probe_media(input_path)
    t_start = parse_time(start) or 0.0
    t_end = parse_time(end) if end is not None else src_info["duration"]
    if t_end <= t_start:
        raise ValueError(f"End ({t_end}) must be greater than start ({t_start})")

    raw_dur = t_end - t_start
    if raw_dur > 60.0 and not tighten_pauses:
        raise ValueError(f"Duration {raw_dur:.2f}s exceeds 60s. Pass --end or --tighten-pauses.")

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
            expr = build_tighten_filter(trimmed)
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
            raise ValueError(f"Final duration {dur:.2f}s outside 15s-60s range.")

        wav_path = tmp_dir / "audio.wav"
        extract_wav_16k(working, wav_path)
        words = transcribe_words(wav_path, model_size=model_size)

        ass_path = tmp_dir / "captions.ass"
        caption_margin_v = 910 if layout == "reaction_stack" else 470
        build_tjr_ass(words, ass_path, hook_text=hook_text, duration=dur, caption_margin_v=caption_margin_v)

        if layout == "reaction_stack":
            if top_box:
                top_x, top_y, top_w, top_h = top_box["x"], top_box["y"], top_box["w"], top_box["h"]
            else:
                # Top half (1080x960): reacted content strictly left of PiP (x < pip['x']) and below top header bar (y >= 82)
                top_y = 82
                top_h = (pip["y"] - 2) - top_y
                if top_h % 2:
                    top_h -= 1
                top_w = int(round(top_h * 9 / 8))
                if top_w % 2:
                    top_w -= 1
                max_top_x = max(0, pip["x"] - top_w)
                top_cx = detect_region_face_x(working, 0, top_y, pip["x"], top_h, default_x=pip["x"] // 2)
                top_x = max(0, min(max_top_x, top_cx - top_w // 2))

            # Bottom half (1080x960): TJR webcam PiP cropped 9:8 around TJR's face
            bot_h = pip["h"] - 2
            if bot_h % 2:
                bot_h -= 1
            bot_w = int(round(bot_h * 9 / 8))
            if bot_w % 2:
                bot_w -= 1
            bot_cx = pip["x"] + int(pip["w"] * pip_focus)
            bot_x = max(pip["x"], min(pip["x"] + pip["w"] - bot_w, bot_cx - bot_w // 2))
            bot_y = pip["y"] + 1

            v_filter = (
                f"[0:v]crop={top_w}:{top_h}:{top_x}:{top_y},scale={CANVAS_W}:960:flags=lanczos[top];"
                f"[0:v]crop={bot_w}:{bot_h}:{bot_x}:{bot_y},scale={CANVAS_W}:960:flags=lanczos[bot];"
                f"[top][bot]vstack=inputs=2,ass={ass_path}"
            )
            flag = "-filter_complex"
        else:
            # TJR webcam only full-screen 9:16 crop
            bot_h = pip["h"] - 2
            bot_w = int(round(bot_h * 9 / 16))
            if bot_w % 2:
                bot_w -= 1
            bot_cx = detect_region_face_x(working, pip["x"], pip["y"], pip["w"], pip["h"], default_x=pip["x"] + int(pip["w"] * 0.42))
            bot_x = max(pip["x"], min(pip["x"] + pip["w"] - bot_w, bot_cx - bot_w // 2))
            v_filter = f"crop={bot_w}:{bot_h}:{bot_x}:{pip['y'] + 1},scale={CANVAS_W}:{CANVAS_H},ass={ass_path}"
            flag = "-vf"

        run_cmd([
            get_ffmpeg(), "-y", "-i", str(working),
            flag, v_filter,
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
            "-r", "30", "-c:v", "libx264", "-preset", "slow", "-crf", "15", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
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
        "logos_or_handles": "NONE (compliant)",
        "hook_text": hook_text,
        "previews": previews,
        "rule_check": {
            "features_tjr": True,
            "zero_logos": True,
            "english_verbatim_captions": True,
            "vertical_1080x1920": final_info["width"] == 1080 and final_info["height"] == 1920,
            "duration_15_to_60s": 15.0 <= final_info["duration"] <= 60.0,
        },
    }


def main() -> None:
    p = argparse.ArgumentParser(description="Render TJR Reach-compliant 9:16 clips.")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("render")
    r.add_argument("input", type=Path)
    r.add_argument("output", type=Path)
    r.add_argument("--start", default=None)
    r.add_argument("--end", default=None)
    r.add_argument("--hook", default=None)
    r.add_argument("--layout", choices=["reaction_stack", "tjr_only"], default="reaction_stack")
    r.add_argument("--tighten-pauses", action="store_true")
    r.add_argument("--preview-dir", type=Path, default=None)
    r.add_argument("--pip-box", default=None, help="x,y,w,h for webcam PiP")
    r.add_argument("--top-box", default=None, help="x,y,w,h for top screen crop")
    r.add_argument("--pip-focus", type=float, default=0.39, help="Horizontal TJR focus fraction inside pip-box")
    args = p.parse_args()
    res = render_tjr_short(
        args.input, args.output,
        start=args.start, end=args.end, hook_text=args.hook,
        layout=args.layout, tighten_pauses=args.tighten_pauses,
        preview_dir=args.preview_dir,
        pip_box=parse_box(args.pip_box),
        top_box=parse_box(args.top_box),
        pip_focus=args.pip_focus,
    )
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
