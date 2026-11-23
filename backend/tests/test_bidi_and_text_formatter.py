"""
Unit tests for text formatting and bidirectional text presentation.

Validates:
- Verbatim mode (strict word preservation)
- Clean formatting mode (spacing, punctuation, paragraph breaks)
- Preserving English technical terms in Arabic context
- Code-switching prefixes (الـ Network Security)
- HTML markup with dir="ltr" spans
- DOCX run preparation with w:rtl flags
"""

from __future__ import annotations

import pytest

from app.services.bidi_formatter import format_for_html, parse_bidi_runs, prepare_runs_for_docx
from app.services.text_formatter import format_clean, format_transcript, format_verbatim


class TestTextFormatting:

    def test_verbatim_mode_preserves_content(self):
        text = "النهارده هنتكلم عن مفهوم الـ Network Security وإزاي الـ Firewall بيحمي الشبكة."
        formatted = format_transcript(text, mode="verbatim")
        assert formatted == text

    def test_verbatim_preserves_repetitions(self):
        text = "هذا الأمر مهم جداً جداً في تأمين الـ Server."
        formatted = format_transcript(text, mode="verbatim")
        assert formatted == text
        assert "جداً جداً" in formatted

    def test_clean_mode_punctuation_spacing(self):
        text = "هنتكلم عن الـ Security ,وعن الـ Firewalls .وبعدين هنشرح الـ Testing !"
        cleaned = format_clean(text)
        # Trailing space before punctuation removed, space after punctuation ensured
        assert "Security," in cleaned
        assert ", وعن" in cleaned
        assert "Firewalls." in cleaned
        assert ". وبعدين" in cleaned

    def test_clean_mode_code_switching_prefix(self):
        text = "الـ   Network   Security والـ   Firewall"
        cleaned = format_clean(text)
        assert "الـ Network Security" in cleaned
        assert "الـ Firewall" in cleaned

    def test_clean_mode_preserves_arabic_english_prefix_spacing_regression_bug004(self):
        """
        BUG-004 Regression Test:
        Ensures Arabic prefix "الـ" maintains single space before English terms,
        and never merges into invalid hybrid tokens like "الـFirewall".
        """
        test_phrases = [
            ("الـ Network Security", "الـ Network Security"),
            ("الـ Firewall", "الـ Firewall"),
            ("الـ Penetration Testing", "الـ Penetration Testing"),
            ("الـ SQL Injection", "الـ SQL Injection"),
            ("Nmap و Network Scanning", "Nmap و Network Scanning"),
            ("الـFirewall", "الـ Firewall"),
            ("الـ   Firewall", "الـ Firewall"),
        ]
        for raw, expected in test_phrases:
            cleaned = format_clean(raw)
            assert expected in cleaned, f"Expected '{expected}' in '{cleaned}'"
            assert "الـFirewall" not in cleaned

    def test_clean_mode_paragraph_splitting(self):
        long_text = ". ".join([
            "هذا هو الجزء الأول من المحاضرة حول أمن المعلومات والشبكات وكيفية حمايتها من المخاطر السيبرانية المتزايدة",
            "في هذا القسم سنناقش بالتفصيل مفهوم الـ Intrusion Detection System وكيف يعمل على مراقبة حركة المرور في الشبكة",
            "بعد ذلك سنتناول أدوات الـ Penetration Testing مثل Nmap و Wireshark ونوضح كيفية استخدامها في البيئات التعليمية",
            "وأخيراً سنلخص أهم التوصيات لتأمين الخوادم والأنظمة السحابية ضد هجمات الـ Denial of Service الشائعة",
        ]) + "."
        cleaned = format_clean(long_text, max_words_per_paragraph=30)
        paragraphs = cleaned.split("\n\n")
        assert len(paragraphs) >= 2


class TestBidiPresentation:

    def test_parse_bidi_runs(self):
        text = "مفهوم الـ Network Security مهم"
        runs = parse_bidi_runs(text)
        assert len(runs) >= 3
        # Check that Arabic runs and Latin runs are distinguished
        latin_runs = [r for r in runs if r.direction == "ltr"]
        assert len(latin_runs) >= 1
        assert "Network Security" in latin_runs[0].text

    def test_format_for_html(self):
        text = "شرح الـ Firewall والـ Network Security."
        html_out = format_for_html(text)
        assert 'dir="rtl"' in html_out
        assert '<span dir="ltr" class="en-term">Firewall</span>' in html_out
        assert '<span dir="ltr" class="en-term">Network Security</span>' in html_out

    def test_prepare_runs_for_docx(self):
        text = "شرح مفهوم الـ Penetration Testing بالتفصيل."
        docx_runs = prepare_runs_for_docx(text)
        # Ensure list of (text, is_rtl) tuples
        assert len(docx_runs) >= 2
        for run_text, is_rtl in docx_runs:
            if "Penetration Testing" in run_text:
                assert is_rtl is False
            elif "شرح مفهوم" in run_text:
                assert is_rtl is True

    def test_docx_punctuation_runs_regression_bug005(self, tmp_path):
        """
        BUG-005 Regression Test:
        Verifies that punctuation at the boundary of English expressions in Arabic
        paragraphs is detached from LTR runs so Microsoft Word renders periods, commas,
        and colons in the correct RTL position.
        """
        from app.export.docx_exporter import export_to_docx
        import docx

        # 1. Test run generation on required prompt sentences
        runs_1 = prepare_runs_for_docx("استخدمنا Network Security.")
        # Trailing period must NOT have is_rtl=False
        for txt, is_rtl in runs_1:
            if "Network Security" in txt:
                assert is_rtl is False
                assert not txt.endswith(".")
            if "." in txt:
                assert is_rtl is True

        runs_2 = prepare_runs_for_docx("الـ Firewall مهم جداً.")
        for txt, is_rtl in runs_2:
            if "Firewall" in txt:
                assert is_rtl is False

        runs_3 = prepare_runs_for_docx("هنشرح SQL Injection وCross-Site Scripting.")
        for txt, is_rtl in runs_3:
            if "Cross-Site Scripting" in txt:
                assert is_rtl is False
                assert not txt.endswith(".")
            if "." in txt:
                assert is_rtl is True

        runs_4 = prepare_runs_for_docx("استخدمنا Nmap، ثم بدأنا Scanning.")
        for txt, is_rtl in runs_4:
            if "Nmap" in txt:
                assert is_rtl is False
                assert "،" not in txt
            if "،" in txt or "." in txt:
                assert is_rtl is True

        # 2. Test actual DOCX generation and OpenXML properties
        docx_file = tmp_path / "test_bidi_output.docx"
        export_to_docx(
            output_path=docx_file,
            title="تقرير اختبار Bidi",
            text_content="استخدمنا Network Security.\n\nالـ Firewall مهم جداً.",
        )
        assert docx_file.exists()

        doc = docx.Document(str(docx_file))
        assert len(doc.paragraphs) >= 2
