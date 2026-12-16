#!/usr/bin/env python3
"""Local stdio MCP server for rule-compliant Clip for Kube short-form video editing."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from mcp.server.fastmcp import FastMCP

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))

from kube_clip_pipeline import (
    extract_wav_16k,
    probe_media,
    render_short,
    transcribe_words,
)

mcp = FastMCP("kube-clip-editor")


@mcp.tool()
def probe_video(video_path: str) -> str:
    """Return width, height, fps, and duration (seconds) of a local video file."""
    return json.dumps(probe_media(Path(video_path)), indent=2)


@mcp.tool()
def transcribe_video(video_path: str, model_size: str = "small.en") -> str:
    """Transcribe a video locally with faster-whisper and return verbatim word timestamps."""
    p = Path(video_path)
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "audio.wav"
        extract_wav_16k(p, wav)
        words = transcribe_words(wav, model_size=model_size)
    return json.dumps({"text": " ".join(w["word"] for w in words), "words": words}, indent=2)


@mcp.tool()
def render_kube_short(
    input_path: str,
    output_path: str,
    start: str | None = None,
    end: str | None = None,
    hook_text: str | None = None,
    layout: str = "screen_share",
    tighten_pauses: bool = False,
    preview_dir: str | None = None,
) -> str:
    """Render a 15-60s 1080x1920 vertical clip with @kubescaled, verbatim captions, and -14 LUFS audio."""
    res = render_short(
        input_path=Path(input_path),
        output_path=Path(output_path),
        start=start,
        end=end,
        hook_text=hook_text,
        layout=layout,
        tighten_pauses=tighten_pauses,
        preview_dir=Path(preview_dir) if preview_dir else None,
    )
    return json.dumps(res, indent=2)


if __name__ == "__main__":
    mcp.run()
