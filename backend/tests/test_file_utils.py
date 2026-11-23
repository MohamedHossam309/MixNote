"""
Tests for file utility functions.
"""

from pathlib import Path

from app.utils.file_utils import (
    format_duration,
    format_file_size,
    is_video_file,
    sanitize_filename,
    validate_upload_extension,
)

import pytest


def test_sanitize_filename_basic():
    assert sanitize_filename("lecture.mp3") == "lecture.mp3"


def test_sanitize_filename_arabic():
    """Arabic filenames should be preserved."""
    result = sanitize_filename("محاضرة_١.mp3")
    assert "محاضرة" in result
    assert result.endswith(".mp3")


def test_sanitize_filename_path_traversal():
    """Path components should be stripped."""
    result = sanitize_filename("../../etc/passwd")
    assert ".." not in result
    assert "/" not in result
    assert "\\" not in result


def test_sanitize_filename_windows_special_chars():
    result = sanitize_filename('file<>:"/\\|?*.mp3')
    assert "<" not in result
    assert ">" not in result
    assert ":" not in result


def test_sanitize_filename_empty():
    assert sanitize_filename("") == "unnamed_file"


def test_validate_upload_extension_audio():
    assert validate_upload_extension("file.mp3") == ".mp3"
    assert validate_upload_extension("file.wav") == ".wav"
    assert validate_upload_extension("file.m4a") == ".m4a"
    assert validate_upload_extension("file.flac") == ".flac"
    assert validate_upload_extension("file.ogg") == ".ogg"


def test_validate_upload_extension_video():
    assert validate_upload_extension("file.mp4") == ".mp4"
    assert validate_upload_extension("file.mkv") == ".mkv"
    assert validate_upload_extension("file.mov") == ".mov"
    assert validate_upload_extension("file.webm") == ".webm"


def test_validate_upload_extension_case_insensitive():
    assert validate_upload_extension("file.MP3") == ".mp3"
    assert validate_upload_extension("file.WAV") == ".wav"


def test_validate_upload_extension_unsupported():
    with pytest.raises(ValueError):
        validate_upload_extension("file.txt")
    with pytest.raises(ValueError):
        validate_upload_extension("file.pdf")
    with pytest.raises(ValueError):
        validate_upload_extension("file.exe")


def test_is_video_file():
    assert is_video_file("lecture.mp4") is True
    assert is_video_file("lecture.mkv") is True
    assert is_video_file("lecture.mp3") is False
    assert is_video_file("lecture.wav") is False


def test_format_file_size():
    assert format_file_size(500) == "500 B"
    assert format_file_size(1024) == "1.0 KB"
    assert format_file_size(1048576) == "1.0 MB"
    assert format_file_size(1073741824) == "1.00 GB"


def test_format_duration():
    assert format_duration(0) == "00:00"
    assert format_duration(65) == "01:05"
    assert format_duration(3661) == "01:01:01"
    assert format_duration(7200) == "02:00:00"
