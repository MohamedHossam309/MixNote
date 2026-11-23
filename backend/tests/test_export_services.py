"""
Unit tests for export services (DOCX, TXT, JSON, SRT, VTT).
"""

from __future__ import annotations

import json
from pathlib import Path
import pytest
import docx

from app.export.docx_exporter import export_to_docx
from app.export.json_exporter import export_to_json
from app.export.srt_exporter import export_to_srt
from app.export.txt_exporter import export_to_txt
from app.export.vtt_exporter import export_to_vtt


class TestExportServices:

    def test_docx_export(self, tmp_path: Path):
        out_docx = tmp_path / "test.docx"
        content = "النهارده هنتكلم عن مفهوم الـ Network Security وإزاي الـ Firewall بيحمي الشبكة."
        export_to_docx(out_docx, title="محاضرة أمن المعلومات", text_content=content, metadata={"duration": "120s"})

        assert out_docx.exists()
        assert out_docx.stat().st_size > 0

        # Read back document structure using python-docx
        doc = docx.Document(str(out_docx))
        assert len(doc.paragraphs) >= 2
        full_text = " ".join([p.text for p in doc.paragraphs])
        assert "Network Security" in full_text
        assert "Firewall" in full_text

    def test_txt_export_utf8(self, tmp_path: Path):
        out_txt = tmp_path / "test.txt"
        content = "النهارده هنتكلم عن مفهوم الـ Network Security."
        export_to_txt(out_txt, title="Security Lecture", text_content=content, metadata={"engine": "qwen-cleo"})

        assert out_txt.exists()
        read_back = out_txt.read_text(encoding="utf-8")
        assert "Network Security" in read_back
        assert "النهارده هنتكلم" in read_back

    def test_json_export(self, tmp_path: Path):
        out_json = tmp_path / "test.json"
        data = {
            "job_id": "test-uuid-1234",
            "raw_text": "مفهوم الـ Penetration Testing",
            "chunks": [{"index": 0, "start": 0.0, "end": 5.0, "text": "مفهوم الـ Penetration Testing"}],
        }
        export_to_json(out_json, data)

        assert out_json.exists()
        with open(out_json, "r", encoding="utf-8") as f:
            loaded = json.load(f)
        assert loaded["job_id"] == "test-uuid-1234"
        assert "Penetration Testing" in loaded["raw_text"]

    def test_srt_export(self, tmp_path: Path):
        out_srt = tmp_path / "test.srt"
        chunks = [
            {"start_time": 0.0, "end_time": 4.5, "raw_text": "النهارده هنتكلم عن الـ Network"},
            {"start_time": 4.5, "end_time": 9.2, "raw_text": "Security وإزاي الـ Firewall بيشتغل"},
        ]
        export_to_srt(out_srt, chunks)

        assert out_srt.exists()
        content = out_srt.read_text(encoding="utf-8")
        assert "00:00:00,000 --> 00:00:04,500" in content
        assert "00:00:04,500 --> 00:00:09,200" in content
        assert "Network" in content

    def test_srt_overlap_elimination(self, tmp_path: Path):
        out_srt = tmp_path / "test_overlap.srt"
        # Overlapping cues: cue 1 ends at 5.0, cue 2 starts at 4.0
        chunks = [
            {"start_time": 0.0, "end_time": 5.0, "text": "الشريحة الأولى"},
            {"start_time": 4.0, "end_time": 8.0, "text": "الشريحة الثانية"},
        ]
        export_to_srt(out_srt, chunks)

        content = out_srt.read_text(encoding="utf-8")
        # Cue 1 end must be clamped to cue 2 start (4.0)
        assert "00:00:00,000 --> 00:00:04,000" in content
        assert "00:00:04,000 --> 00:00:08,000" in content

    def test_vtt_export(self, tmp_path: Path):
        out_vtt = tmp_path / "test.vtt"
        chunks = [
            {"start_time": 1.0, "end_time": 3.0, "raw_text": "مرحبا بكم"},
        ]
        export_to_vtt(out_vtt, chunks)

        assert out_vtt.exists()
        content = out_vtt.read_text(encoding="utf-8")
        assert "WEBVTT" in content
        assert "00:00:01.000 --> 00:00:03.000" in content
        assert "مرحبا بكم" in content

    def test_vtt_overlap_elimination(self, tmp_path: Path):
        out_vtt = tmp_path / "test_overlap.vtt"
        # Overlapping cues
        chunks = [
            {"start_time": 0.0, "end_time": 6.0, "text": "أول"},
            {"start_time": 5.0, "end_time": 10.0, "text": "ثان"},
        ]
        export_to_vtt(out_vtt, chunks)

        content = out_vtt.read_text(encoding="utf-8")
        assert "00:00:00.000 --> 00:00:05.000" in content
        assert "00:00:05.000 --> 00:00:10.000" in content
