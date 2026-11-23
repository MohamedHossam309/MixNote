"""
Tests for language and bidi utilities.
"""

from app.utils.language_utils import (
    detect_paragraph_direction,
    detect_primary_script,
    is_arabic_text,
    is_mixed_text,
    normalize_arabic_punctuation,
    split_into_bidi_runs,
)


def test_detect_primary_script_arabic():
    assert detect_primary_script("مرحبا بالعالم") == "arabic"


def test_detect_primary_script_latin():
    assert detect_primary_script("Hello World") == "latin"


def test_detect_primary_script_mixed():
    text = "النهارده هنتكلم عن Network Security"
    assert detect_primary_script(text) == "mixed"


def test_detect_primary_script_empty():
    assert detect_primary_script("") == "neutral"


def test_is_arabic_text():
    assert is_arabic_text("مرحبا بالعالم") is True
    assert is_arabic_text("Hello World") is False


def test_is_mixed_text():
    assert is_mixed_text("النهارده هنتكلم عن Network Security") is True
    assert is_mixed_text("مرحبا بالعالم") is False
    assert is_mixed_text("Hello World") is False


def test_split_into_bidi_runs_pure_arabic():
    runs = split_into_bidi_runs("مرحبا بالعالم")
    assert len(runs) == 1
    assert runs[0].script == "arabic"
    assert runs[0].direction == "rtl"


def test_split_into_bidi_runs_pure_latin():
    runs = split_into_bidi_runs("Hello World")
    assert len(runs) == 1
    assert runs[0].script == "latin"
    assert runs[0].direction == "ltr"


def test_split_into_bidi_runs_mixed():
    text = "النهارده هنتكلم عن Network Security وإزاي"
    runs = split_into_bidi_runs(text)
    assert len(runs) == 3
    assert runs[0].script == "arabic"
    assert runs[1].script == "latin"
    assert "Network" in runs[1].text
    assert runs[2].script == "arabic"


def test_split_into_bidi_runs_empty():
    runs = split_into_bidi_runs("")
    assert runs == []


def test_detect_paragraph_direction_arabic_first():
    text = "النهارده هنتكلم عن Network Security"
    assert detect_paragraph_direction(text) == "rtl"


def test_detect_paragraph_direction_english_first():
    text = "Network Security is important للشبكة"
    assert detect_paragraph_direction(text) == "ltr"


def test_normalize_arabic_punctuation():
    text = "كلمة, كلمة أخرى"
    result = normalize_arabic_punctuation(text)
    assert "،" in result
