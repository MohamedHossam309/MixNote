"""
Technical Glossary Service for MixNote (Prompt 4.6).

Provides conservative, boundary-aware correction suggestions for common speech-to-text
phonetic misrecognitions of English technical terminology in Arabic-English code-switched speech.

Core Design Rules:
1. Never overwrite or mutate raw ASR output (raw_text is immutable).
2. Boundary-aware regex token matching (\\b) to prevent corrupting substrings.
3. Keep suggestions distinct from applied corrections.
4. User-configurable terms with canonical capitalization and spelling.
5. Explicit user control over applying suggestions.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any


@dataclass
class GlossaryTerm:
    canonical: str  # Canonical technical term with proper spelling & casing (e.g., "OmniRoute")
    aliases: list[str]  # Known phonetic ASR misrecognitions (e.g., ["omnirote", "omnirout"])
    category: str = "general"  # e.g., "tool", "architecture", "protocol", "agent"
    case_sensitive: bool = False


@dataclass
class GlossarySuggestion:
    canonical: str
    original: str
    start: int
    end: int
    confidence: float
    category: str


# Standard baseline glossary for modern AI & Software Development terms
DEFAULT_TECHNICAL_GLOSSARY: list[GlossaryTerm] = [
    GlossaryTerm(
        canonical="OmniRoute",
        aliases=["omnirote", "omnirout", "omnyroute", "omnyrote"],
        category="tool",
    ),
    GlossaryTerm(
        canonical="MCP Servers",
        aliases=["mcb servers", "mcb server", "mcp server", "mcb surface"],
        category="protocol",
    ),
    GlossaryTerm(
        canonical="Task Observer",
        aliases=["task ob server", "task observer", "task ob surface"],
        category="agent",
    ),
    GlossaryTerm(
        canonical="Headroom",
        aliases=["head room", "hedroom", "head-room"],
        category="tool",
    ),
    GlossaryTerm(
        canonical="Cloud Code Setup",
        aliases=["cloud code setup", "cloud code set up", "cloud code setup"],
        category="tool",
    ),
    GlossaryTerm(
        canonical="Subagents",
        aliases=["sub agents", "sub-agents", "subagent", "sub agent"],
        category="architecture",
    ),
    GlossaryTerm(
        canonical="Skills",
        aliases=["skills", "skill"],
        category="architecture",
    ),
    GlossaryTerm(
        canonical="API",
        aliases=["api", "a.p.i."],
        category="protocol",
    ),
    GlossaryTerm(
        canonical="CLI",
        aliases=["cli", "c.l.i."],
        category="tool",
    ),
    GlossaryTerm(
        canonical="Docker",
        aliases=["dokker", "dokar"],
        category="tool",
    ),
    GlossaryTerm(
        canonical="FastAPI",
        aliases=["fast api", "fastapi"],
        category="framework",
    ),
    # Cybersecurity & Penetration Testing Terms (Prompt 4.8)
    GlossaryTerm(
        canonical="CVE",
        aliases=["cve", "c.v.e", "c.v.e.", "سي في اي", "سي في إي"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="CVSS",
        aliases=["cvss", "c.v.s.s", "c.v.s.s."],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="Burp Suite",
        aliases=["burp suite", "burpsuite", "burp", "برب سويت", "بيرب سويت"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="Nmap",
        aliases=["nmap", "n map", "in-map", "in map", "ان ماب", "إن ماب"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="Shodan",
        aliases=["shodan", "shodin", "شو دان", "شودان"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="RCE",
        aliases=["rce", "remote code execution", "ريموت كود اكسكيوشن", "ريموت كود إكسكيوشن"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="HTTP",
        aliases=["http", "h.t.t.p."],
        category="protocol",
    ),
    GlossaryTerm(
        canonical="HTTPS",
        aliases=["https", "h.t.t.p.s."],
        category="protocol",
    ),
    GlossaryTerm(
        canonical="PHP",
        aliases=["php", "p.h.p", "p.h.p.", "بي اتش بي", "بي إتش بي"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="Web Shell",
        aliases=["webshell", "web shell", "ويب شيل"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="Reverse Shell",
        aliases=["reverse shell", "reverseshell", "ريفرس شيل"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="Metasploit",
        aliases=["metasploit", "ميتا سبلوت", "ميتاسبلويت", "ميتا سبلويت"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="Scanning",
        aliases=["scanning", "اسكاننج", "سكاننج"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="Enumeration",
        aliases=["enumeration", "inumeration", "اينوميريشن", "انوميريشن"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="Vulnerability",
        aliases=["vulnerability", "vulnerabilities", "فاستغلال", "فولنربلتي"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="Exploitation",
        aliases=["exploitation", "exploit", "اكسبلويتشن", "إكسبلويتشن"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="Privilege Escalation",
        aliases=["privilege escalation", "privesc", "priv esc"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="SQL Injection",
        aliases=["sql injection", "sqli", "اس كيو ال انجكشن", "إس كيو إل إنجكشن"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="XSS",
        aliases=["xss", "cross site scripting", "cross-site scripting"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="SSRF",
        aliases=["ssrf", "server side request forgery"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="LFI",
        aliases=["lfi", "local file inclusion"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="RFI",
        aliases=["rfi", "remote file inclusion"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="OWASP",
        aliases=["owasp", "اواسب", "أواسب"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="Firewall",
        aliases=["firewall", "fire wall", "فاير وول", "فايروول"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="WAF",
        aliases=["waf", "web application firewall", "واف"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="Bug Bounty",
        aliases=["bug bounty", "bugbounty", "باج باونتي", "بق باونتي", "بج باونتي"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="By the way",
        aliases=["by the way", "by theway", "البيضاوية", "باي ذا واي"],
        category="phrase",
    ),
    GlossaryTerm(
        canonical="Brute Forcing",
        aliases=["brute forcing", "bruteforcing", "brute force", "bruteforce", "fruit forcing", "بروت فورس", "بروت فورسنج"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="ffuf",
        aliases=["ffuf", "فاص", "فاف", "اف اف يو اف"],
        category="tool",
    ),
    GlossaryTerm(
        canonical="Subdomains",
        aliases=["subdomains", "subdomain", "sub-domains", "sub-domain", "سب دومينز", "سب دومين", "سبدومينز", "سبدومين"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="Sublist3r",
        aliases=["sublist3r", "sublister", "سب ليستير", "سب لستر"],
        category="tool",
    ),
    GlossaryTerm(
        canonical="OWASP Amass",
        aliases=["owasp amass", "amass", "أماس", "اماس"],
        category="tool",
    ),
    GlossaryTerm(
        canonical="crt.sh",
        aliases=["crt.sh", "crt sh", "سي ار تي دوت اس اتش"],
        category="tool",
    ),
    GlossaryTerm(
        canonical="Wordlist",
        aliases=["wordlist", "word list", "word-list", "ورود list", "ورد list", "وورد ليست"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="Hidden Directories",
        aliases=["hidden directories", "hidden directory", "دايركتوريز مخفية"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="Directory Enumeration",
        aliases=["directory enumeration", "dir enumeration", "دايركتوري انوميريشن"],
        category="cybersecurity",
    ),
    GlossaryTerm(
        canonical="Discord",
        aliases=["discord", "ديس كرد", "ديسكورد"],
        category="tool",
    ),
    GlossaryTerm(
        canonical="فايلات",
        aliases=["فويلات"],
        category="dialect",
    ),
]


class TechnicalGlossaryService:
    """Conservative glossary analyzer for technical code-switching speech."""

    def __init__(self, terms: list[GlossaryTerm] | None = None):
        self.terms = terms if terms is not None else DEFAULT_TECHNICAL_GLOSSARY

    def find_suggestions(self, text: str) -> list[GlossarySuggestion]:
        """
        Scan text using strict word boundaries to find misrecognized technical terms.
        Returns a list of non-overlapping suggestions without modifying the input text.
        """
        suggestions: list[GlossarySuggestion] = []
        if not text:
            return suggestions

        for term in self.terms:
            patterns = [re.escape(a) for a in term.aliases]
            if not patterns:
                continue

            # Word boundary regex matching whole terms only
            # Matches English words or phrases bounded by whitespace, punctuation, or Arabic characters
            combined_pattern = r"(?<![A-Za-z0-9])(" + "|".join(patterns) + r")(?![A-Za-z0-9])"
            flags = re.IGNORECASE if not term.case_sensitive else 0

            for match in re.finditer(combined_pattern, text, flags=flags):
                orig_span = match.group(1)
                # If already matches canonical exactly, skip suggestion
                if orig_span == term.canonical:
                    continue

                suggestions.append(
                    GlossarySuggestion(
                        canonical=term.canonical,
                        original=orig_span,
                        start=match.start(1),
                        end=match.end(1),
                        confidence=0.95 if orig_span.lower() in [a.lower() for a in term.aliases] else 0.85,
                        category=term.category,
                    )
                )

        # Sort suggestions by start offset and eliminate overlaps
        suggestions.sort(key=lambda s: s.start)
        filtered: list[GlossarySuggestion] = []
        last_end = -1
        for s in suggestions:
            if s.start >= last_end:
                filtered.append(s)
                last_end = s.end

        return filtered

    def apply_confirmed_corrections(
        self,
        text: str,
        confirmed_suggestions: list[GlossarySuggestion] | list[dict[str, Any]],
    ) -> str:
        """
        Apply only user-confirmed glossary suggestions to produce a corrected clean transcript.
        Applied in reverse offset order to maintain correct string index offsets.
        Never alters the original source input string.
        """
        if not text or not confirmed_suggestions:
            return text

        # Normalize dicts to objects if necessary
        items = []
        for cs in confirmed_suggestions:
            if isinstance(cs, dict):
                items.append(
                    GlossarySuggestion(
                        canonical=cs["canonical"],
                        original=cs["original"],
                        start=cs["start"],
                        end=cs["end"],
                        confidence=cs.get("confidence", 1.0),
                        category=cs.get("category", "general"),
                    )
                )
            else:
                items.append(cs)

        # Sort in reverse order by start offset so replacements don't invalidate previous indices
        items.sort(key=lambda s: s.start, reverse=True)

        result = text
        for item in items:
            prefix = result[: item.start]
            suffix = result[item.end :]
            # Verify slice matches expected original text
            current_slice = result[item.start : item.end]
            if current_slice.lower() == item.original.lower():
                result = prefix + item.canonical + suffix

        return result

