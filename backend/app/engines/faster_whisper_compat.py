"""
Windows Security & Smart App Control compatibility bridge for Faster-Whisper.

Resolves Windows Smart App Control (SAC) and Windows Defender Application
Control (WDAC) blocking unsigned PyAV native binaries (av/codec/context.pyd).

Faster-Whisper (CTranslate2) does not natively require PyAV for inference;
PyAV is only imported at module level for its file decoding utility.
This module installs an in-memory compatibility bridge in sys.modules and
provides a robust audio decoder using SoundFile and system FFmpeg.
"""

from __future__ import annotations

import io
import logging
from pathlib import Path
import subprocess
import sys
import types
from typing import BinaryIO, Union

import numpy as np

logger = logging.getLogger(__name__)

_COMPAT_APPLIED = False


def fallback_decode_audio(
    input_file: Union[str, Path, bytes, BinaryIO],
    sampling_rate: int = 16000,
    split_stereo: bool = False,
) -> Union[np.ndarray, tuple[np.ndarray, np.ndarray]]:
    """
    Safe audio decoding fallback using SoundFile and Gyan.FFmpeg.
    Drop-in replacement for faster_whisper.audio.decode_audio.
    """
    # 1. Try reading directly with soundfile if input is a path or seekable buffer
    if isinstance(input_file, (str, Path)) or hasattr(input_file, "seek"):
        try:
            import soundfile as sf

            data, sr = sf.read(input_file, dtype="float32")
            if sr == sampling_rate:
                if split_stereo:
                    if data.ndim == 1:
                        return data, data
                    return data[:, 0], data[:, 1]
                if data.ndim > 1:
                    return data.mean(axis=1)
                return data
        except Exception:
            # Fall back to FFmpeg subprocess
            pass

    # 2. Universal decoding via system FFmpeg
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-threads", "0",
        "-i", str(input_file) if isinstance(input_file, (str, Path)) else "pipe:0",
        "-f", "s16le",
        "-ac", "2" if split_stereo else "1",
        "-ar", str(sampling_rate),
        "-",
    ]

    input_bytes: bytes | None = None
    if isinstance(input_file, bytes):
        input_bytes = input_file
    elif hasattr(input_file, "read"):
        if hasattr(input_file, "seek"):
            try:
                input_file.seek(0)
            except Exception:
                pass
        input_bytes = input_file.read()

    try:
        res = subprocess.run(
            cmd,
            input=input_bytes,
            capture_output=True,
            check=True,
        )
    except subprocess.CalledProcessError as exc:
        err_msg = exc.stderr.decode("utf-8", errors="ignore") if exc.stderr else str(exc)
        raise RuntimeError(f"FFmpeg audio decoding failed: {err_msg}") from exc

    audio = np.frombuffer(res.stdout, dtype=np.int16).astype(np.float32) / 32768.0

    if split_stereo:
        left_channel = audio[0::2]
        right_channel = audio[1::2]
        return left_channel, right_channel

    return audio


def ensure_faster_whisper_compat() -> bool:
    """
    Ensure faster-whisper can be imported and executed cleanly without
    triggering Windows Security / Smart App Control blocks on PyAV.

    Returns True if compatibility bridge was activated or already in place.
    """
    global _COMPAT_APPLIED
    if _COMPAT_APPLIED:
        return True

    pyav_works = False
    try:
        # Test if av is already imported or can be imported cleanly
        import av  # noqa: F401
        import av.codec.context  # noqa: F401
        pyav_works = True
    except (ImportError, OSError):
        pyav_works = False

    if pyav_works:
        _COMPAT_APPLIED = True
        return True

    logger.info(
        "PyAV native binary blocked by Windows Security (SAC/WDAC) or missing. "
        "Activating MixNote SoundFile/FFmpeg compatibility bridge for faster-whisper."
    )

    # Purge any partial/broken 'av' modules from sys.modules
    for mod_name in list(sys.modules.keys()):
        if mod_name == "av" or mod_name.startswith("av."):
            del sys.modules[mod_name]

    # Construct mock hierarchy for av
    av_mock = types.ModuleType("av")
    av_audio_mock = types.ModuleType("av.audio")
    av_resampler_mock = types.ModuleType("av.audio.resampler")
    av_fifo_mock = types.ModuleType("av.audio.fifo")
    av_error_mock = types.ModuleType("av.error")
    av_codec_mock = types.ModuleType("av.codec")
    av_video_mock = types.ModuleType("av.video")
    av_filter_mock = types.ModuleType("av.filter")

    av_error_mock.InvalidDataError = type("InvalidDataError", (Exception,), {})
    av_audio_mock.resampler = av_resampler_mock
    av_audio_mock.fifo = av_fifo_mock
    av_mock.audio = av_audio_mock
    av_mock.error = av_error_mock
    av_mock.codec = av_codec_mock
    av_mock.video = av_video_mock
    av_mock.filter = av_filter_mock

    # Register in sys.modules
    sys.modules["av"] = av_mock
    sys.modules["av.audio"] = av_audio_mock
    sys.modules["av.audio.resampler"] = av_resampler_mock
    sys.modules["av.audio.fifo"] = av_fifo_mock
    sys.modules["av.error"] = av_error_mock
    sys.modules["av.codec"] = av_codec_mock
    sys.modules["av.video"] = av_video_mock
    sys.modules["av.filter"] = av_filter_mock

    # Import faster_whisper submodules and patch decode_audio
    try:
        import faster_whisper.audio
        import faster_whisper.transcribe

        faster_whisper.audio.decode_audio = fallback_decode_audio
        faster_whisper.transcribe.decode_audio = fallback_decode_audio

        if "faster_whisper" in sys.modules:
            sys.modules["faster_whisper"].decode_audio = fallback_decode_audio

        logger.info("Successfully patched faster_whisper.decode_audio with SoundFile/FFmpeg bridge")
    except Exception as exc:
        logger.debug("Deferred patching faster_whisper until loaded: %s", exc)

    _COMPAT_APPLIED = True
    return True
