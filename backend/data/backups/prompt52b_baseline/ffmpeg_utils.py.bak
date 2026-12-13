"""
FFmpeg and FFprobe utility functions.

Handles auto-detection of FFmpeg installation paths on Windows,
including WinGet, Chocolatey, Scoop, and manual installations.
Provides wrappers for common audio extraction operations.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from pathlib import Path

from app.config import get_settings

logger = logging.getLogger(__name__)


# ── FFmpeg Path Discovery ────────────────────────────────────────────


def _find_in_winget() -> Path | None:
    """Check common WinGet FFmpeg install locations."""
    winget_base = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    if not winget_base.exists():
        return None

    for package_dir in winget_base.iterdir():
        if "FFmpeg" in package_dir.name or "ffmpeg" in package_dir.name:
            # Search recursively for ffmpeg.exe inside the package
            for ffmpeg_path in package_dir.rglob("ffmpeg.exe"):
                return ffmpeg_path
    return None


def _find_in_scoop() -> Path | None:
    """Check Scoop FFmpeg install location."""
    scoop_dir = Path(os.environ.get("USERPROFILE", "")) / "scoop" / "apps" / "ffmpeg" / "current" / "bin" / "ffmpeg.exe"
    return scoop_dir if scoop_dir.exists() else None


def _find_in_choco() -> Path | None:
    """Check Chocolatey FFmpeg install location."""
    choco_dir = Path("C:/ProgramData/chocolatey/bin/ffmpeg.exe")
    return choco_dir if choco_dir.exists() else None


def find_ffmpeg() -> Path | None:
    """
    Locate the FFmpeg executable.

    Search order:
    1. User-configured path in settings
    2. System PATH
    3. WinGet packages
    4. Scoop packages
    5. Chocolatey packages
    """
    settings = get_settings()

    # 1. User-configured path
    if settings.ffmpeg_path:
        user_path = Path(settings.ffmpeg_path)
        if user_path.exists():
            return user_path
        logger.warning("Configured FFmpeg path does not exist: %s", user_path)

    # 2. System PATH
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return Path(system_ffmpeg)

    # 3-5. Package manager locations (Windows-specific)
    for finder in [_find_in_winget, _find_in_scoop, _find_in_choco]:
        result = finder()
        if result:
            logger.info("Found FFmpeg via package manager: %s", result)
            return result

    return None


def find_ffprobe() -> Path | None:
    """Locate FFprobe, typically in the same directory as FFmpeg."""
    settings = get_settings()

    # User-configured path
    if settings.ffprobe_path:
        user_path = Path(settings.ffprobe_path)
        if user_path.exists():
            return user_path

    # Check PATH
    system_ffprobe = shutil.which("ffprobe")
    if system_ffprobe:
        return Path(system_ffprobe)

    # Try to find it next to FFmpeg
    ffmpeg_path = find_ffmpeg()
    if ffmpeg_path:
        ffprobe_path = ffmpeg_path.parent / "ffprobe.exe"
        if ffprobe_path.exists():
            return ffprobe_path
        # Also try without .exe (cross-platform)
        ffprobe_path = ffmpeg_path.parent / "ffprobe"
        if ffprobe_path.exists():
            return ffprobe_path

    return None


# ── Cached paths ─────────────────────────────────────────────────────

_ffmpeg_path: Path | None = None
_ffprobe_path: Path | None = None
_paths_resolved = False


def get_ffmpeg_path() -> Path:
    """Get the FFmpeg path, raising if not found."""
    global _ffmpeg_path, _paths_resolved
    if not _paths_resolved:
        _resolve_paths()
    if _ffmpeg_path is None:
        raise FileNotFoundError(
            "FFmpeg not found. Install FFmpeg and ensure it is on your PATH, "
            "or set MIXNOTE_FFMPEG_PATH in your .env file.\n"
            "Install via: winget install Gyan.FFmpeg"
        )
    return _ffmpeg_path


def get_ffprobe_path() -> Path:
    """Get the FFprobe path, raising if not found."""
    global _ffprobe_path, _paths_resolved
    if not _paths_resolved:
        _resolve_paths()
    if _ffprobe_path is None:
        raise FileNotFoundError(
            "FFprobe not found. It is usually installed alongside FFmpeg."
        )
    return _ffprobe_path


def _resolve_paths() -> None:
    """Resolve and cache FFmpeg/FFprobe paths."""
    global _ffmpeg_path, _ffprobe_path, _paths_resolved
    _ffmpeg_path = find_ffmpeg()
    _ffprobe_path = find_ffprobe()
    _paths_resolved = True
    if _ffmpeg_path:
        logger.info("FFmpeg found: %s", _ffmpeg_path)
    else:
        logger.warning("FFmpeg not found on system")
    if _ffprobe_path:
        logger.info("FFprobe found: %s", _ffprobe_path)
    else:
        logger.warning("FFprobe not found on system")


def check_ffmpeg_available() -> tuple[bool, str | None]:
    """Check if FFmpeg is available and return its version string."""
    try:
        ffmpeg = get_ffmpeg_path()
        result = subprocess.run(
            [str(ffmpeg), "-version"],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if result.returncode == 0:
            # First line contains version info
            version_line = result.stdout.split("\n")[0]
            return True, version_line
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    return False, None


# ── Audio Probing ────────────────────────────────────────────────────


def probe_audio(file_path: Path) -> dict:
    """
    Get audio file metadata using FFprobe.

    Returns a dict with:
    - duration: float (seconds)
    - sample_rate: int
    - channels: int
    - codec: str
    - format_name: str
    - bit_rate: int | None
    """
    ffprobe = get_ffprobe_path()

    cmd = [
        str(ffprobe),
        "-v", "quiet",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(file_path),
    ]

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=30,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )

    if result.returncode != 0:
        raise RuntimeError(
            f"FFprobe failed for {file_path.name}: {result.stderr[:500]}"
        )

    data = json.loads(result.stdout)

    # Find the audio stream
    audio_stream = None
    for stream in data.get("streams", []):
        if stream.get("codec_type") == "audio":
            audio_stream = stream
            break

    if audio_stream is None:
        raise ValueError(f"No audio stream found in {file_path.name}")

    format_info = data.get("format", {})

    return {
        "duration": float(format_info.get("duration", 0)),
        "sample_rate": int(audio_stream.get("sample_rate", 0)),
        "channels": int(audio_stream.get("channels", 0)),
        "codec": audio_stream.get("codec_name", "unknown"),
        "format_name": format_info.get("format_name", "unknown"),
        "bit_rate": int(format_info["bit_rate"]) if "bit_rate" in format_info else None,
    }


def probe_media_deep(file_path: Path) -> dict:
    """
    Perform comprehensive media inspection for Smart Processing Modes.
    Detects duration, container, video stream, and all individual audio streams.
    Enables user selection between multiple audio tracks and smart stream copy.
    """
    ffprobe = get_ffprobe_path()

    cmd = [
        str(ffprobe),
        "-v", "quiet",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(file_path),
    ]

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=30,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )

    if result.returncode != 0:
        raise RuntimeError(
            f"FFprobe failed for {file_path.name}: {result.stderr[:500]}"
        )

    data = json.loads(result.stdout)
    format_info = data.get("format", {})
    duration = float(format_info.get("duration", 0.0))
    format_name = format_info.get("format_name", "unknown")
    file_size = int(format_info.get("size", 0)) if "size" in format_info else file_path.stat().st_size

    has_video = False
    video_codec = None
    audio_streams = []

    stream_idx = 0
    default_stream_idx = 0

    for stream in data.get("streams", []):
        ctype = stream.get("codec_type")
        if ctype == "video" and not has_video:
            # Skip attached pictures / album art
            disposition = stream.get("disposition", {})
            if not disposition.get("attached_pic", 0):
                has_video = True
                video_codec = stream.get("codec_name")
        elif ctype == "audio":
            global_idx = int(stream.get("index", stream_idx))
            tags = stream.get("tags", {})
            disposition = stream.get("disposition", {})
            is_default = bool(disposition.get("default", 0))
            if is_default and default_stream_idx == 0:
                default_stream_idx = global_idx

            audio_streams.append({
                "index": global_idx,  # Container global stream index (matches FFprobe)
                "audio_index": stream_idx,  # Audio-relative index (0, 1, 2...)
                "codec": stream.get("codec_name", "unknown"),
                "sample_rate": int(stream.get("sample_rate", 0)),
                "channels": int(stream.get("channels", 1)),
                "channel_layout": stream.get("channel_layout"),
                "bit_rate": int(stream.get("bit_rate")) if stream.get("bit_rate") else None,
                "title": tags.get("title") or tags.get("handler_name"),
                "language": tags.get("language"),
            })
            stream_idx += 1

    if not audio_streams:
        raise ValueError(f"No audio stream found in media file '{file_path.name}'.")

    if default_stream_idx == 0 and audio_streams:
        default_stream_idx = audio_streams[0]["index"]

    return {
        "duration_seconds": duration,
        "container_format": format_name,
        "file_size_bytes": file_size,
        "has_video": has_video,
        "video_codec": video_codec,
        "audio_stream_count": len(audio_streams),
        "audio_streams": audio_streams,
        "default_stream_index": default_stream_idx,
    }


def resolve_target_audio_stream(input_path: Path, requested_index: int = 0) -> dict:
    """
    Resolve the target audio stream from container inspection.
    Matches against global container index first, then audio-relative index,
    falling back to default or first available audio stream.
    Eliminates ambiguity between container stream index and audio-relative index.
    """
    try:
        probe_info = probe_media_deep(input_path)
        streams = probe_info.get("audio_streams", [])
        if not streams:
            return {"index": requested_index, "audio_index": 0, "codec": "unknown"}

        # 1. Match container global stream index
        for s in streams:
            if s["index"] == requested_index:
                return s

        # 2. Match audio-relative index
        for s in streams:
            if s.get("audio_index") == requested_index:
                return s

        # 3. Fallback to default or first stream
        default_idx = probe_info.get("default_stream_index")
        for s in streams:
            if s["index"] == default_idx:
                return s
        return streams[0]
    except Exception as exc:
        logger.warning(
            "Could not deep-probe streams for %s: %s; using index %d",
            input_path.name, exc, requested_index
        )
        return {"index": requested_index, "audio_index": requested_index, "codec": "unknown"}


# ── Audio Extraction ────────────────────────────────────────────────


def extract_audio_to_wav(
    input_path: Path,
    output_path: Path,
    sample_rate: int = 16000,
    mono: bool = True,
    audio_stream_index: int = 0,
) -> Path:
    """
    Extract and convert audio to 16kHz mono WAV format.

    This uses FFmpeg streaming (pipe/file output), so the entire
    input file is NOT loaded into RAM.

    Args:
        input_path: Source audio/video file.
        output_path: Destination WAV file path.
        sample_rate: Target sample rate (default 16kHz for ASR models).
        mono: Whether to downmix to mono (default True).
        audio_stream_index: Audio stream index (global container index or audio-relative index).

    Returns:
        Path to the output WAV file.
    """
    ffmpeg = get_ffmpeg_path()
    resolved_stream = resolve_target_audio_stream(input_path, audio_stream_index)
    target_global_idx = resolved_stream["index"]

    cmd = [
        str(ffmpeg),
        "-i", str(input_path),
        "-vn",  # Discard video
        "-map", f"0:{target_global_idx}",
        "-acodec", "pcm_s16le",
        "-ar", str(sample_rate),
    ]

    if mono:
        cmd.extend(["-ac", "1"])

    cmd.extend([
        "-y",  # Overwrite output
        str(output_path),
    ])

    logger.info("Extracting audio: %s (global stream %d) -> %s", input_path.name, target_global_idx, output_path.name)

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=3600,  # 1 hour max for very long files
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )

    if result.returncode != 0:
        # Fallback without explicit -map if single stream failed
        if audio_stream_index == 0:
            cmd_fallback = [
                str(ffmpeg),
                "-i", str(input_path),
                "-vn",
                "-acodec", "pcm_s16le",
                "-ar", str(sample_rate),
            ]
            if mono:
                cmd_fallback.extend(["-ac", "1"])
            cmd_fallback.extend(["-y", str(output_path)])
            fallback_res = subprocess.run(
                cmd_fallback,
                capture_output=True,
                text=True,
                timeout=3600,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            if fallback_res.returncode == 0:
                logger.info("Audio extraction fallback succeeded: %s", output_path.name)
                return output_path
        raise RuntimeError(
            f"FFmpeg audio extraction failed: {result.stderr[:1000]}"
        )

    if not output_path.exists() or output_path.stat().st_size == 0:
        raise RuntimeError("FFmpeg produced an empty or missing output file")

    logger.info("Audio extraction complete: %s (%.1f MB)",
                output_path.name, output_path.stat().st_size / (1024 * 1024))

    return output_path


def extract_audio_deliverable(
    input_path: Path,
    output_path: Path,
    target_format: str = "mp3",
    audio_stream_index: int = 0,
) -> dict:
    """
    Extract or convert audio into a user-downloadable deliverable (MP3, WAV, M4A).
    Implements intelligent stream copy (-c:a copy) when original codec and container match,
    avoiding unnecessary re-encoding and preserving pristine audio fidelity.
    Uses disk-backed FFmpeg streaming without loading media into memory.
    """
    ffmpeg = get_ffmpeg_path()
    target_format = target_format.lower().lstrip(".")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Resolve target audio stream unambiguously
    resolved_stream = resolve_target_audio_stream(input_path, audio_stream_index)
    target_global_idx = resolved_stream["index"]
    src_codec = resolved_stream.get("codec", "unknown").lower()

    # Determine if stream copy (-c:a copy) is compatible
    stream_copy_supported = False
    if target_format == "m4a" and src_codec in {"aac", "alac"}:
        stream_copy_supported = True
    elif target_format == "mp3" and src_codec in {"mp3"}:
        stream_copy_supported = True

    cmd = [
        str(ffmpeg),
        "-i", str(input_path),
        "-vn",  # discard video
        "-map", f"0:{target_global_idx}",
    ]

    if stream_copy_supported:
        cmd.extend(["-c:a", "copy"])
        logger.info(
            "Extracting deliverable %s via stream copy (codec=%s, stream=%d)",
            output_path.name,
            src_codec,
            target_global_idx,
        )
    else:
        # Controlled conversion with sensible defaults
        if target_format == "mp3":
            cmd.extend(["-c:a", "libmp3lame", "-b:a", "192k"])
        elif target_format == "m4a":
            cmd.extend(["-c:a", "aac", "-b:a", "192k"])
        elif target_format == "wav":
            cmd.extend(["-c:a", "pcm_s16le"])
        else:
            raise ValueError(f"Unsupported deliverable format '{target_format}'. Supported: mp3, wav, m4a")

    cmd.extend(["-y", str(output_path)])

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=3600,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )

    if result.returncode != 0:
        # If stream copy failed due to bitstream container mismatch, retry with transcode
        if stream_copy_supported:
            logger.warning("Stream copy failed, falling back to transcode for %s", output_path.name)
            cmd_fallback = [
                str(ffmpeg),
                "-i", str(input_path),
                "-vn",
                "-map", f"0:{target_global_idx}",
            ]
            if target_format == "mp3":
                cmd_fallback.extend(["-c:a", "libmp3lame", "-b:a", "192k"])
            elif target_format == "m4a":
                cmd_fallback.extend(["-c:a", "aac", "-b:a", "192k"])
            else:
                cmd_fallback.extend(["-c:a", "pcm_s16le"])
            cmd_fallback.extend(["-y", str(output_path)])
            fb_res = subprocess.run(
                cmd_fallback,
                capture_output=True,
                text=True,
                timeout=3600,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            if fb_res.returncode == 0:
                actual_size = output_path.stat().st_size
                output_probe = probe_audio(output_path)
                return {
                    "output_path": str(output_path),
                    "format": target_format,
                    "codec": output_probe.get("codec", target_format),
                    "duration_seconds": output_probe.get("duration", 0.0),
                    "file_size_bytes": actual_size,
                    "stream_copied": False,
                }
        raise RuntimeError(f"FFmpeg audio export failed: {result.stderr[:1000]}")

    if not output_path.exists() or output_path.stat().st_size == 0:
        raise RuntimeError(f"FFmpeg produced empty audio deliverable for '{output_path.name}'.")

    actual_size = output_path.stat().st_size
    output_probe = probe_audio(output_path)

    return {
        "output_path": str(output_path),
        "format": target_format,
        "codec": output_probe.get("codec", target_format),
        "duration_seconds": output_probe.get("duration", 0.0),
        "file_size_bytes": actual_size,
        "stream_copied": stream_copy_supported,
    }


def extract_audio_segment(
    input_path: Path,
    output_path: Path,
    start_seconds: float,
    duration_seconds: float,
    sample_rate: int = 16000,
) -> Path:
    """
    Extract a specific time segment from an audio file.

    Uses FFmpeg's -ss (seek) and -t (duration) for efficient
    extraction without decoding the entire file.

    Args:
        input_path: Source audio file (already converted to WAV preferred).
        output_path: Destination file for the segment.
        start_seconds: Start time in seconds.
        duration_seconds: Duration to extract in seconds.
        sample_rate: Target sample rate.

    Returns:
        Path to the extracted segment.
    """
    ffmpeg = get_ffmpeg_path()

    cmd = [
        str(ffmpeg),
        "-ss", f"{start_seconds:.3f}",
        "-i", str(input_path),
        "-t", f"{duration_seconds:.3f}",
        "-acodec", "pcm_s16le",
        "-ar", str(sample_rate),
        "-ac", "1",
        "-y",
        str(output_path),
    ]

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=60,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )

    if result.returncode != 0:
        raise RuntimeError(
            f"Segment extraction failed at {start_seconds:.1f}s: "
            f"{result.stderr[:500]}"
        )

    return output_path
