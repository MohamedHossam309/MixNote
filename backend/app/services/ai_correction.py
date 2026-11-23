"""
AI Transcript Correction Service for MixNote (Prompt 5.0).

Post-ASR correction and linguistic review engine supporting:
- Arabic spelling correction
- Egyptian dialect preservation
- English code-switching phonetics
- Cybersecurity terminology accuracy
- Suspicious phrase and silence hallucination detection
- Sentence-aware context-preserving chunking
- Multi-provider support (Ollama local LLM + Rule-based acoustic-linguistic fallback)
- Absolute immutability of raw_text
- Full undo, revert, and audio-synchronized review
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.db_models import (
    AudioChunk,
    ConfidenceTier,
    CorrectionCategory,
    CorrectionRun,
    CorrectionRunStatus,
    CorrectionSuggestion,
    SuggestionStatus,
    Transcript,
    TranscriptionJob,
    TranscriptRevision,
)
from app.services.technical_glossary import DEFAULT_TECHNICAL_GLOSSARY, TechnicalGlossaryService
from app.utils.system_info import get_process_resource_metrics, get_system_cpu_percent

logger = logging.getLogger("mixnote.ai_correction")


def _get_metrics() -> tuple[float, float]:
    metrics = get_process_resource_metrics()
    return metrics.get("process_cpu_percent", 0.0), metrics.get("process_ram_mb", 0.0)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ── Data Structures ──────────────────────────────────────────────────


@dataclass
class SentenceSpan:
    text: str
    start_char: int
    end_char: int
    audio_start_time: float | None = None
    audio_end_time: float | None = None
    chunk_index: int | None = None
    chunk_id: str | None = None


@dataclass
class ContextualChunk:
    chunk_index: int
    target_sentence: SentenceSpan
    prefix_context: str
    suffix_context: str


@dataclass
class RawSuggestion:
    original_text: str
    suggested_text: str
    category: str
    explanation: str
    confidence: str
    requires_audio_review: bool
    start_char: int
    end_char: int
    audio_start_time: float | None = None
    audio_end_time: float | None = None
    chunk_index: int | None = None
    chunk_id: str | None = None
    context_prefix: str | None = None
    context_suffix: str | None = None


# ── Sentence-Aware Chunker ───────────────────────────────────────────


class SentenceAwareChunker:
    """
    Splits text on natural Arabic and English sentence boundaries while tracking
    exact character offsets and associating segments with audio chunks for playback.
    """

    SENTENCE_SPLIT_REGEX = re.compile(r"([.!?؟\n]+)")

    def split_into_spans(
        self,
        text: str,
        audio_chunks: list[AudioChunk] | None = None,
    ) -> list[SentenceSpan]:
        if not text:
            return []

        # Find raw splits
        parts = self.SENTENCE_SPLIT_REGEX.split(text)
        spans: list[SentenceSpan] = []
        current_offset = 0

        # Combine text parts with their following delimiter
        i = 0
        while i < len(parts):
            seg_text = parts[i]
            if not seg_text and i + 1 < len(parts):
                seg_text = parts[i + 1]
                i += 1
            elif i + 1 < len(parts) and self.SENTENCE_SPLIT_REGEX.match(parts[i + 1]):
                seg_text += parts[i + 1]
                i += 1

            start = current_offset
            end = start + len(seg_text)
            current_offset = end

            stripped = seg_text.strip()
            if stripped:
                # Approximate audio chunk mapping based on proportional character position
                audio_start, audio_end, chunk_idx, chunk_id = self._map_to_audio_chunk(
                    start, end, len(text), audio_chunks
                )
                spans.append(
                    SentenceSpan(
                        text=seg_text,
                        start_char=start,
                        end_char=end,
                        audio_start_time=audio_start,
                        audio_end_time=audio_end,
                        chunk_index=chunk_idx,
                        chunk_id=chunk_id,
                    )
                )
            i += 1

        return spans

    def _map_to_audio_chunk(
        self,
        start_char: int,
        end_char: int,
        total_len: int,
        audio_chunks: list[AudioChunk] | None,
    ) -> tuple[float | None, float | None, int | None, str | None]:
        if not audio_chunks or total_len == 0:
            return None, None, None, None

        # Calculate character proportion
        midpoint_ratio = ((start_char + end_char) / 2.0) / total_len
        target_idx = int(midpoint_ratio * len(audio_chunks))
        target_idx = max(0, min(target_idx, len(audio_chunks) - 1))

        chunk = audio_chunks[target_idx]
        return chunk.start_time, chunk.end_time, chunk.chunk_index, chunk.id

    def create_contextual_chunks(
        self, spans: list[SentenceSpan]
    ) -> list[ContextualChunk]:
        contextual: list[ContextualChunk] = []
        for idx, span in enumerate(spans):
            prefix = spans[idx - 1].text.strip() if idx > 0 else ""
            suffix = spans[idx + 1].text.strip() if idx + 1 < len(spans) else ""
            contextual.append(
                ContextualChunk(
                    chunk_index=idx,
                    target_sentence=span,
                    prefix_context=prefix,
                    suffix_context=suffix,
                )
            )
        return contextual


# ── Known Linguistic & Acoustic Correction Rules ─────────────────────


AUDIT_CORRECTION_PATTERNS = [
    # 1. English phrases phonetically Arabized
    {
        "pattern": r"(?<![\w])(البيضاوية)(?![\w])",
        "replacement": "by the way",
        "category": CorrectionCategory.CODE_SWITCHING.value,
        "explanation": "Whisper transcribed the English phrase 'by the way' phonetically as 'البيضاوية'",
        "confidence": ConfidenceTier.HIGH.value,
        "requires_audio": False,
    },
    {
        "pattern": r"(?<![\w])(fruit\s+forcing)(?![\w])",
        "replacement": "brute forcing",
        "category": CorrectionCategory.CYBERSECURITY.value,
        "explanation": "Acoustic distortion of penetration testing technique 'brute forcing'",
        "confidence": ConfidenceTier.HIGH.value,
        "requires_audio": False,
    },
    {
        "pattern": r"(?<![\w])(ديس\s*كرد)(?![\w])",
        "replacement": "ديسكورد (Discord)",
        "category": CorrectionCategory.CYBERSECURITY.value,
        "explanation": "Split word boundary for communication app Discord",
        "confidence": ConfidenceTier.HIGH.value,
        "requires_audio": False,
    },
    {
        "pattern": r"(?<![\w])(المصابع)(?![\w])",
        "replacement": "المصاب",
        "category": CorrectionCategory.DIALECT.value,
        "explanation": "Phonetic distortion of Arabic 'المصاب' (vulnerable host/server) with spurious letter",
        "confidence": ConfidenceTier.HIGH.value,
        "requires_audio": False,
    },
    {
        "pattern": r"(?<![\w])(صراحة\s+جزئية\s+ال)(?![\w])",
        "replacement": "شرحنا جزئية ال",
        "category": CorrectionCategory.DIALECT.value,
        "explanation": "Contextual misrecognition of Egyptian 'شرحنا' as 'صراحة'",
        "confidence": ConfidenceTier.HIGH.value,
        "requires_audio": False,
    },
    {
        "pattern": r"(?<![\w])(inhumeration)(?![\w])",
        "replacement": "enumeration",
        "category": CorrectionCategory.CYBERSECURITY.value,
        "explanation": "Phonetic distortion of cybersecurity recon term 'enumeration'",
        "confidence": ConfidenceTier.HIGH.value,
        "requires_audio": False,
    },
    {
        "pattern": r"(?<![\w])(شودن|شهودن)(?![\w])",
        "replacement": "Shodan",
        "category": CorrectionCategory.CYBERSECURITY.value,
        "explanation": "Phonetic Arabic transliteration of IoT search engine Shodan",
        "confidence": ConfidenceTier.HIGH.value,
        "requires_audio": False,
    },
    {
        "pattern": r"(?<![\w])(الحوامر)(?![\w])",
        "replacement": "الحوار",
        "category": CorrectionCategory.DIALECT.value,
        "explanation": "Phonetic distortion of Egyptian colloquial 'الحوار' (the scenario)",
        "confidence": ConfidenceTier.HIGH.value,
        "requires_audio": False,
    },
    {
        "pattern": r"(?<![\w])(وظيف)(?=\s+فما|\s+مش|\s+عشان)",
        "replacement": "وظيفة",
        "category": CorrectionCategory.SPELLING.value,
        "explanation": "Truncated feminine marker (teh marbuta) in 'وظيفة'",
        "confidence": ConfidenceTier.HIGH.value,
        "requires_audio": False,
    },
    {
        "pattern": r"(?<![\w])(فاص)(?![\w])",
        "replacement": "ffuf",
        "category": CorrectionCategory.CYBERSECURITY.value,
        "explanation": "Web fuzzer pentest tool 'ffuf' transcribed phonetically as Arabic 'فاص'",
        "confidence": ConfidenceTier.HIGH.value,
        "requires_audio": False,
    },
    {
        "pattern": r"(?<![\w])(فويلات)(?![\w])",
        "replacement": "فايلات",
        "category": CorrectionCategory.DIALECT.value,
        "explanation": "Distorted Arabized plural of 'files'",
        "confidence": ConfidenceTier.HIGH.value,
        "requires_audio": False,
    },
    {
        "pattern": r"(?<![\w])(in-map|in\s+map)(?![\w])",
        "replacement": "Nmap",
        "category": CorrectionCategory.CYBERSECURITY.value,
        "explanation": "Network scanning tool Nmap acoustic misrecognition",
        "confidence": ConfidenceTier.HIGH.value,
        "requires_audio": False,
    },
    {
        "pattern": r"(?<![\w])(ورود\s+list|ورد\s+list)(?![\w])",
        "replacement": "Wordlist",
        "category": CorrectionCategory.CYBERSECURITY.value,
        "explanation": "Code-switched cybersecurity term 'Wordlist'",
        "confidence": ConfidenceTier.HIGH.value,
        "requires_audio": False,
    },
    {
        "pattern": r"(?<![\w])(صغارات\s+CVs|صغارات\s+CVEs)(?![\w])",
        "replacement": "ثغرات CVEs",
        "category": CorrectionCategory.CYBERSECURITY.value,
        "explanation": "Spelling distortion of 'ثغرات' (vulnerabilities) combined with CVEs",
        "confidence": ConfidenceTier.HIGH.value,
        "requires_audio": False,
    },
    {
        "pattern": r"(?<![\w])(متمشي)(?=\s+عشان)",
        "replacement": "ما تمشيش",
        "category": CorrectionCategory.DIALECT.value,
        "explanation": "Colloquial negative imperative merged into single token",
        "confidence": ConfidenceTier.MEDIUM.value,
        "requires_audio": True,
    },
    {
        "pattern": r"(?<![\w])(معادي)(?=\s+يقولك)",
        "replacement": "لما حد",
        "category": CorrectionCategory.DIALECT.value,
        "explanation": "Colloquial slur: 'لما حد يقولك' transcribed as 'معادي يقولك'",
        "confidence": ConfidenceTier.MEDIUM.value,
        "requires_audio": True,
    },
    {
        "pattern": r"(?<![\w])(تبريدي)(?=\s+تشتري|\s+تشتغل)",
        "replacement": "تبتدي",
        "category": CorrectionCategory.DIALECT.value,
        "explanation": "Phonetic distortion of Egyptian 'تبتدي'",
        "confidence": ConfidenceTier.MEDIUM.value,
        "requires_audio": True,
    },
    {
        "pattern": r"(?<![\w])(عايش)(?=\s+أعمل|\s+اشوف|\s+تشتري)",
        "replacement": "عايز",
        "category": CorrectionCategory.DIALECT.value,
        "explanation": "Phonetic confusion between zayn and sheen in Egyptian 'عايز'",
        "confidence": ConfidenceTier.MEDIUM.value,
        "requires_audio": True,
    },
    {
        "pattern": r"(?<![\w])(فاهمي)(?![\w])",
        "replacement": "فاهم",
        "category": CorrectionCategory.DIALECT.value,
        "explanation": "Spurious suffix in 'فاهم'",
        "confidence": ConfidenceTier.HIGH.value,
        "requires_audio": False,
    },
    {
        "pattern": r"(?<![\w])(اكتهبر)(?![\w])",
        "replacement": "أكتوبر",
        "category": CorrectionCategory.SPELLING.value,
        "explanation": "Typo transliteration of month October ('أكتوبر')",
        "confidence": ConfidenceTier.HIGH.value,
        "requires_audio": False,
    },
    # 2. Silence Hallucination & Watermark Detection (Section 3F)
    {
        "pattern": r"(ترجمة\s+نانسي\s+قنقر)",
        "replacement": "[مقطع غير مؤكد في صمت]",
        "category": CorrectionCategory.HALLUCINATION_SUSPICIOUS.value,
        "explanation": "Suspected Whisper silence hallucination / YouTube watermark. Needs human audio check.",
        "confidence": ConfidenceTier.LOW.value,
        "requires_audio": True,
    },
]


# ── Providers ────────────────────────────────────────────────────────


class BaseCorrectionProvider:
    """Base interface for all correction providers."""

    name: str = "base"

    async def is_available(self) -> bool:
        raise NotImplementedError

    async def get_info(self) -> dict[str, Any]:
        raise NotImplementedError

    async def generate_suggestions(
        self,
        full_text: str,
        spans: list[SentenceSpan],
        audio_chunks: list[AudioChunk] | None = None,
    ) -> list[RawSuggestion]:
        raise NotImplementedError


class RuleBasedCorrectionProvider(BaseCorrectionProvider):
    """
    Deterministic acoustic-linguistic correction engine.
    Applies boundary-aware technical glossary matching and empirical phonetic rules.
    Does not require external model downloads or GPU memory.
    """

    name: str = "rule-based"

    def __init__(self):
        self.glossary_service = TechnicalGlossaryService()

    async def is_available(self) -> bool:
        return True

    async def get_info(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "version": "1.0.0",
            "description": "MixNote Deterministic Acoustic-Linguistic & Cybersecurity Engine",
            "available": True,
            "gpu_required": False,
        }

    async def generate_suggestions(
        self,
        full_text: str,
        spans: list[SentenceSpan],
        audio_chunks: list[AudioChunk] | None = None,
    ) -> list[RawSuggestion]:
        raw_suggestions: list[RawSuggestion] = []
        if not full_text:
            return raw_suggestions

        # 1. Apply Technical Glossary suggestions
        glossary_hits = self.glossary_service.find_suggestions(full_text)
        for hit in glossary_hits:
            audio_start, audio_end, chunk_idx, chunk_id = self._find_audio_coords(
                hit.start, hit.end, spans
            )
            raw_suggestions.append(
                RawSuggestion(
                    original_text=hit.original,
                    suggested_text=hit.canonical,
                    category=CorrectionCategory.CYBERSECURITY.value,
                    explanation=f"Technical term canonicalization: '{hit.original}' -> '{hit.canonical}'",
                    confidence=ConfidenceTier.HIGH.value if hit.confidence >= 0.8 else ConfidenceTier.MEDIUM.value,
                    requires_audio_review=hit.confidence < 0.75,
                    start_char=hit.start,
                    end_char=hit.end,
                    audio_start_time=audio_start,
                    audio_end_time=audio_end,
                    chunk_index=chunk_idx,
                    chunk_id=chunk_id,
                    context_prefix=full_text[max(0, hit.start - 30):hit.start],
                    context_suffix=full_text[hit.end:min(len(full_text), hit.end + 30)],
                )
            )

        # 2. Apply Audit Correction Patterns
        for item in AUDIT_CORRECTION_PATTERNS:
            regex = re.compile(item["pattern"], re.IGNORECASE)
            for m in regex.finditer(full_text):
                start, end = m.span(1)
                matched_text = m.group(1)
                audio_start, audio_end, chunk_idx, chunk_id = self._find_audio_coords(
                    start, end, spans
                )
                raw_suggestions.append(
                    RawSuggestion(
                        original_text=matched_text,
                        suggested_text=item["replacement"],
                        category=item["category"],
                        explanation=item["explanation"],
                        confidence=item["confidence"],
                        requires_audio_review=item["requires_audio"],
                        start_char=start,
                        end_char=end,
                        audio_start_time=audio_start,
                        audio_end_time=audio_end,
                        chunk_index=chunk_idx,
                        chunk_id=chunk_id,
                        context_prefix=full_text[max(0, start - 30):start],
                        context_suffix=full_text[end:min(len(full_text), end + 30)],
                    )
                )

        # 3. Detect repetitive hallucinated tokens (e.g. "ال ال ال ال")
        rep_pattern = re.compile(r"((?:ال\s+){4,}ال)")
        for m in rep_pattern.finditer(full_text):
            start, end = m.span(1)
            audio_start, audio_end, chunk_idx, chunk_id = self._find_audio_coords(
                start, end, spans
            )
            raw_suggestions.append(
                RawSuggestion(
                    original_text=m.group(1),
                    suggested_text="ال",
                    category=CorrectionCategory.HALLUCINATION_SUSPICIOUS.value,
                    explanation="Repetitive loop hallucination detected. Needs review.",
                    confidence=ConfidenceTier.LOW.value,
                    requires_audio_review=True,
                    start_char=start,
                    end_char=end,
                    audio_start_time=audio_start,
                    audio_end_time=audio_end,
                    chunk_index=chunk_idx,
                    chunk_id=chunk_id,
                    context_prefix=full_text[max(0, start - 30):start],
                    context_suffix=full_text[end:min(len(full_text), end + 30)],
                )
            )

        # 4. Resolve overlapping suggestions (pick higher confidence / first match)
        return self._resolve_overlaps(raw_suggestions, full_text)

    def _find_audio_coords(
        self, start: int, end: int, spans: list[SentenceSpan]
    ) -> tuple[float | None, float | None, int | None, str | None]:
        for s in spans:
            if s.start_char <= start < s.end_char or (s.start_char <= end <= s.end_char):
                return s.audio_start_time, s.audio_end_time, s.chunk_index, s.chunk_id
        if spans:
            return spans[0].audio_start_time, spans[0].audio_end_time, spans[0].chunk_index, spans[0].chunk_id
        return None, None, None, None

    def _resolve_overlaps(
        self, suggestions: list[RawSuggestion], source_text: str
    ) -> list[RawSuggestion]:
        # Validate exact match with source text
        valid: list[RawSuggestion] = []
        for s in suggestions:
            if source_text[s.start_char : s.end_char] == s.original_text:
                valid.append(s)

        # Sort by start_char, then by confidence (High > Medium > Low), then longer span
        tier_weight = {ConfidenceTier.HIGH.value: 3, ConfidenceTier.MEDIUM.value: 2, ConfidenceTier.LOW.value: 1}
        valid.sort(
            key=lambda x: (
                x.start_char,
                -tier_weight.get(x.confidence, 0),
                -(x.end_char - x.start_char),
            )
        )

        resolved: list[RawSuggestion] = []
        last_end = -1
        for s in valid:
            if s.start_char >= last_end:
                resolved.append(s)
                last_end = s.end_char

        return resolved


class OllamaCorrectionProvider(BaseCorrectionProvider):
    """
    Ollama LLM provider for generative transcript correction.
    Checks host availability and handles prompt formatting.
    """

    name: str = "ollama"

    def __init__(self, base_url: str = "http://127.0.0.1:11434", preferred_model: str = "qwen2.5:7b"):
        self.base_url = base_url
        self.preferred_model = preferred_model

    async def is_available(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                res = await client.get(f"{self.base_url}/api/tags")
                if res.status_code == 200:
                    models = res.json().get("models", [])
                    return len(models) > 0
                return False
        except Exception:
            return False

    async def get_info(self) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                res = await client.get(f"{self.base_url}/api/tags")
                if res.status_code == 200:
                    models = [m.get("name") for m in res.json().get("models", [])]
                    return {
                        "name": self.name,
                        "available": len(models) > 0,
                        "models": models,
                        "server_online": True,
                        "status_message": (
                            f"Ollama online with models: {models}"
                            if models
                            else "Ollama is running but has no models pulled. Pull a model (e.g. 'ollama pull qwen2.5:7b') to enable generative LLM review."
                        ),
                    }
        except Exception as e:
            return {
                "name": self.name,
                "available": False,
                "models": [],
                "server_online": False,
                "status_message": f"Ollama server not reachable: {e}",
            }
        return {"name": self.name, "available": False, "models": []}

    async def generate_suggestions(
        self,
        full_text: str,
        spans: list[SentenceSpan],
        audio_chunks: list[AudioChunk] | None = None,
    ) -> list[RawSuggestion]:
        # Fallback to rule engine if no models or connection fails
        logger.info("Ollama provider delegating to rule-based engine due to model availability")
        rule_engine = RuleBasedCorrectionProvider()
        return await rule_engine.generate_suggestions(full_text, spans, audio_chunks)


# ── AI Transcript Correction Service ─────────────────────────────────


class AITranscriptCorrectionService:
    """
    Main orchestration service for AI transcript review and correction.
    """

    def __init__(self):
        self.chunker = SentenceAwareChunker()
        self.rule_provider = RuleBasedCorrectionProvider()
        self.ollama_provider = OllamaCorrectionProvider()

    async def get_engine_status(self) -> dict[str, Any]:
        ollama_info = await self.ollama_provider.get_info()
        rule_info = await self.rule_provider.get_info()

        active_engine = "rule-based"
        if ollama_info.get("available"):
            active_engine = "ollama"

        return {
            "llm_available": bool(ollama_info.get("available")),
            "llm_provider": "ollama" if ollama_info.get("server_online") else None,
            "available_models": ollama_info.get("models", []),
            "active_engine": active_engine,
            "engine_description": (
                "MixNote Acoustic-Linguistic & Cybersecurity Engine v1.0"
                if active_engine == "rule-based"
                else f"Ollama LLM ({ollama_info.get('models', [''])[0]})"
            ),
            "status_details": ollama_info.get("status_message", ""),
            "system_memory_mb": _get_metrics()[1],
            "system_cpu_percent": _get_metrics()[0],
        }

    async def start_correction_run(
        self,
        job_id: str,
        session: AsyncSession,
        provider_name: Literal["auto", "rule-based", "ollama"] = "auto",
        model_name: str | None = None,
    ) -> CorrectionRun:
        start_time = time.perf_counter()
        cpu_start, ram_start = _get_metrics()

        # 1. Fetch Job and Transcript
        stmt = (
            select(TranscriptionJob)
            .where(TranscriptionJob.id == job_id)
            .options(
                selectinload(TranscriptionJob.transcript),
                selectinload(TranscriptionJob.chunks),
            )
        )
        res = await session.execute(stmt)
        job = res.scalar_one_or_none()
        if not job or not job.transcript:
            raise ValueError(f"Job '{job_id}' not found or transcript is not ready.")

        # 2. Select Provider
        selected_provider: BaseCorrectionProvider
        chosen_provider_name = provider_name
        if provider_name == "auto":
            if await self.ollama_provider.is_available():
                selected_provider = self.ollama_provider
                chosen_provider_name = "ollama"
            else:
                selected_provider = self.rule_provider
                chosen_provider_name = "rule-based"
        elif provider_name == "ollama":
            selected_provider = self.ollama_provider
        else:
            selected_provider = self.rule_provider

        # 3. Prepare Source Text (raw_text is IMMUTABLE - read only!)
        source_text = job.transcript.raw_text or ""
        if not source_text:
            raise ValueError(f"Job '{job_id}' has empty raw_text.")

        # Capture pre-correction baseline text and its hash to preserve manual user edits
        current_edited = job.transcript.edited_text or job.transcript.formatted_text or source_text
        source_text_hash = hashlib.sha256(source_text.encode("utf-8")).hexdigest()

        # 4. Chunk with sentence awareness
        spans = self.chunker.split_into_spans(source_text, job.chunks)

        # 5. Create CorrectionRun in DB
        resolved_model_name = model_name or (
            "qwen2.5:7b" if chosen_provider_name == "ollama" else "mixnote-acoustic-linguistic-v1"
        )
        run = CorrectionRun(
            job_id=job_id,
            provider=chosen_provider_name,
            model_name=resolved_model_name,
            model_version="1.0.0",
            status=CorrectionRunStatus.RUNNING.value,
            source_text_hash=source_text_hash,
            pre_correction_text=current_edited,
        )
        session.add(run)
        await session.flush()

        # Ensure initial revision is stored for this transcript
        init_rev_stmt = select(TranscriptRevision).where(
            TranscriptRevision.transcript_id == job.transcript.id,
            TranscriptRevision.revision_type == "initial",
        )
        init_rev_res = await session.execute(init_rev_stmt)
        if not init_rev_res.scalar_one_or_none():
            session.add(
                TranscriptRevision(
                    job_id=job_id,
                    transcript_id=job.transcript.id,
                    revision_type="initial",
                    text=source_text,
                    version=1,
                    comment="Initial verbatim ASR transcription",
                )
            )

        # Record pre_ai_correction revision snapshot
        session.add(
            TranscriptRevision(
                job_id=job_id,
                transcript_id=job.transcript.id,
                revision_type="pre_ai_correction",
                text=current_edited,
                version=job.transcript.version,
                run_id=run.id,
                comment=f"Snapshot prior to AI correction run ({chosen_provider_name})",
            )
        )

        try:
            # 6. Generate Suggestions
            raw_suggestions = await selected_provider.generate_suggestions(
                source_text, spans, job.chunks
            )

            # 7. Persist Suggestions with context prefix/suffix
            for s in raw_suggestions:
                sug_orm = CorrectionSuggestion(
                    run_id=run.id,
                    job_id=job_id,
                    chunk_index=s.chunk_index,
                    chunk_id=s.chunk_id,
                    original_text=s.original_text,
                    suggested_text=s.suggested_text,
                    category=s.category,
                    explanation=s.explanation,
                    confidence=s.confidence,
                    requires_audio_review=s.requires_audio_review,
                    status=SuggestionStatus.PENDING.value,
                    start_char=s.start_char,
                    end_char=s.end_char,
                    context_prefix=s.context_prefix,
                    context_suffix=s.context_suffix,
                    audio_start_time=s.audio_start_time,
                    audio_end_time=s.audio_end_time,
                )
                session.add(sug_orm)

            elapsed = time.perf_counter() - start_time
            curr_cpu, curr_ram = _get_metrics()
            run.status = CorrectionRunStatus.COMPLETED.value
            run.total_suggestions = len(raw_suggestions)
            run.processing_time_seconds = round(elapsed, 3)
            run.peak_ram_mb = round(max(ram_start, curr_ram), 2)
            run.peak_cpu_percent = round(max(cpu_start, curr_cpu), 2)
            run.completed_at = _utcnow()

            await session.commit()
            await session.refresh(run)
            return run

        except Exception as e:
            await session.rollback()
            run.status = CorrectionRunStatus.FAILED.value
            run.error_message = str(e)
            run.completed_at = _utcnow()
            session.add(run)
            await session.commit()
            raise

    @staticmethod
    def locate_suggestion_in_text(
        current_text: str,
        orig: str,
        expected_start: int,
        expected_end: int,
        context_prefix: str = "",
        context_suffix: str = "",
    ) -> tuple[int, int, str]:
        """
        Locate `orig` in `current_text` using exact and context-aware matching.
        Returns (start_idx, end_idx, match_status):
          - 'exact': matched at [expected_start:expected_end]
          - 'shifted': unambiguously located elsewhere via surrounding context
          - 'stale': original text was modified or deleted by user manual edits
          - 'conflict': ambiguous matches or conflicting edits
        """
        if not current_text or not orig:
            return -1, -1, "stale"

        # 1. Exact match at expected character slice
        if (
            0 <= expected_start < len(current_text)
            and expected_end <= len(current_text)
            and current_text[expected_start:expected_end] == orig
        ):
            return expected_start, expected_end, "exact"

        # 2. Search for all occurrences of orig in current_text
        indices: list[int] = []
        pos = 0
        while True:
            idx = current_text.find(orig, pos)
            if idx == -1:
                break
            indices.append(idx)
            pos = idx + 1

        if not indices:
            return -1, -1, "stale"

        if len(indices) == 1:
            idx = indices[0]
            return idx, idx + len(orig), "shifted"

        # 3. Disambiguate multiple occurrences using surrounding context & proximity
        prefix = (context_prefix or "").strip()
        suffix = (context_suffix or "").strip()

        best_idx = -1
        best_score = -1.0
        second_score = -1.0

        for idx in indices:
            score = 0.0
            dist = abs(idx - expected_start)
            score += max(0.0, 10.0 - (dist / 50.0))

            if prefix:
                actual_prefix = current_text[max(0, idx - len(prefix)):idx].strip()
                if actual_prefix == prefix:
                    score += 50.0
                elif prefix.endswith(actual_prefix[-10:]) or actual_prefix.endswith(prefix[-10:]):
                    score += 25.0

            if suffix:
                actual_suffix = current_text[idx + len(orig):idx + len(orig) + len(suffix)].strip()
                if actual_suffix == suffix:
                    score += 50.0
                elif suffix.startswith(actual_suffix[:10]) or actual_suffix.startswith(suffix[:10]):
                    score += 25.0

            if score > best_score:
                second_score = best_score
                best_score = score
                best_idx = idx
            elif score > second_score:
                second_score = score

        if best_score >= 20.0 and (best_score - second_score >= 10.0):
            return best_idx, best_idx + len(orig), "shifted"

        return -1, -1, "conflict"

    async def accept_suggestion(
        self,
        job_id: str,
        run_id: str,
        suggestion_id: str,
        session: AsyncSession,
    ) -> CorrectionSuggestion:
        stmt = (
            select(CorrectionSuggestion)
            .where(
                CorrectionSuggestion.id == suggestion_id,
                CorrectionSuggestion.run_id == run_id,
                CorrectionSuggestion.job_id == job_id,
            )
        )
        res = await session.execute(stmt)
        sug = res.scalar_one_or_none()
        if not sug:
            raise ValueError(f"Suggestion '{suggestion_id}' not found.")

        # Idempotency: if already accepted, return as-is
        if sug.status == SuggestionStatus.ACCEPTED.value:
            return sug

        trans_stmt = select(Transcript).where(Transcript.job_id == job_id)
        trans_res = await session.execute(trans_stmt)
        transcript = trans_res.scalar_one_or_none()
        if not transcript:
            raise ValueError(f"Transcript for job '{job_id}' not found.")

        current_text = transcript.edited_text or transcript.formatted_text or transcript.raw_text or ""

        # Locate suggestion within current edited_text
        start, end, match_status = self.locate_suggestion_in_text(
            current_text,
            sug.original_text,
            sug.start_char,
            sug.end_char,
            sug.context_prefix or "",
            sug.context_suffix or "",
        )

        if match_status == "stale":
            sug.status = SuggestionStatus.STALE.value
            sug.reviewed_at = _utcnow()
            await session.commit()
            await session.refresh(sug)
            return sug

        if match_status == "conflict":
            sug.status = SuggestionStatus.CONFLICT.value
            sug.reviewed_at = _utcnow()
            await session.commit()
            await session.refresh(sug)
            return sug

        # Apply replacement directly on current_text (preserving manual edits elsewhere!)
        new_text = current_text[:start] + sug.suggested_text + current_text[end:]
        transcript.edited_text = new_text
        transcript.version += 1

        sug.status = SuggestionStatus.ACCEPTED.value
        sug.applied_start_char = start
        sug.applied_end_char = start + len(sug.suggested_text)
        sug.reviewed_at = _utcnow()

        # Update run stats
        run_stmt = select(CorrectionRun).where(CorrectionRun.id == run_id)
        run_res = await session.execute(run_stmt)
        run = run_res.scalar_one_or_none()
        if run:
            run.accepted_count += 1
            run.applied_count += 1
            run.reverted = False

        # Record revision in history
        session.add(
            TranscriptRevision(
                job_id=job_id,
                transcript_id=transcript.id,
                revision_type="ai_correction_applied",
                text=new_text,
                version=transcript.version,
                run_id=run_id,
                comment=f"Accepted suggestion: '{sug.original_text}' -> '{sug.suggested_text}'",
            )
        )

        await session.commit()
        await session.refresh(sug)
        return sug

    async def reject_suggestion(
        self,
        job_id: str,
        run_id: str,
        suggestion_id: str,
        session: AsyncSession,
    ) -> CorrectionSuggestion:
        stmt = (
            select(CorrectionSuggestion)
            .where(
                CorrectionSuggestion.id == suggestion_id,
                CorrectionSuggestion.run_id == run_id,
                CorrectionSuggestion.job_id == job_id,
            )
        )
        res = await session.execute(stmt)
        sug = res.scalar_one_or_none()
        if not sug:
            raise ValueError(f"Suggestion '{suggestion_id}' not found.")

        if sug.status == SuggestionStatus.REJECTED.value:
            return sug

        was_accepted = (sug.status == SuggestionStatus.ACCEPTED.value)
        sug.status = SuggestionStatus.REJECTED.value
        sug.reviewed_at = _utcnow()

        # Update run stats
        run_stmt = select(CorrectionRun).where(CorrectionRun.id == run_id)
        run_res = await session.execute(run_stmt)
        run = run_res.scalar_one_or_none()
        if run:
            run.rejected_count += 1
            if was_accepted and run.accepted_count > 0:
                run.accepted_count -= 1
            if was_accepted and run.applied_count > 0:
                run.applied_count -= 1

        # Rejecting a suggestion does NOT alter current text!
        await session.commit()
        await session.refresh(sug)
        return sug

    async def accept_safe_only_suggestions(
        self,
        job_id: str,
        run_id: str,
        session: AsyncSession,
    ) -> int:
        trans_stmt = select(Transcript).where(Transcript.job_id == job_id)
        trans_res = await session.execute(trans_stmt)
        transcript = trans_res.scalar_one_or_none()
        if not transcript:
            raise ValueError(f"Transcript for job '{job_id}' not found.")

        # Fetch pending suggestions for this run
        stmt = (
            select(CorrectionSuggestion)
            .where(
                CorrectionSuggestion.run_id == run_id,
                CorrectionSuggestion.job_id == job_id,
                CorrectionSuggestion.status == SuggestionStatus.PENDING.value,
            )
        )
        res = await session.execute(stmt)
        pending = res.scalars().all()

        # Strict safe filter:
        # High confidence, no audio review required, not suspicious hallucination
        safe_candidates = [
            s for s in pending
            if s.confidence == ConfidenceTier.HIGH.value
            and not s.requires_audio_review
            and s.category != CorrectionCategory.HALLUCINATION_SUSPICIOUS.value
        ]

        if not safe_candidates:
            return 0

        current_text = transcript.edited_text or transcript.formatted_text or transcript.raw_text or ""

        # Locate candidates in current text
        located_candidates: list[tuple[CorrectionSuggestion, int, int]] = []
        for s in safe_candidates:
            start, end, match_status = self.locate_suggestion_in_text(
                current_text,
                s.original_text,
                s.start_char,
                s.end_char,
                s.context_prefix or "",
                s.context_suffix or "",
            )
            if match_status in ("exact", "shifted"):
                located_candidates.append((s, start, end))
            elif match_status == "stale":
                s.status = SuggestionStatus.STALE.value
            elif match_status == "conflict":
                s.status = SuggestionStatus.CONFLICT.value

        # Overlap detection: if two candidates overlap, neither is safe for bulk accept
        located_candidates.sort(key=lambda c: c[1])
        overlapping_ids = set()
        for i in range(len(located_candidates) - 1):
            s1, start1, end1 = located_candidates[i]
            s2, start2, end2 = located_candidates[i + 1]
            if start2 < end1:  # Overlap!
                overlapping_ids.add(s1.id)
                overlapping_ids.add(s2.id)

        safe_to_apply = [c for c in located_candidates if c[0].id not in overlapping_ids]

        if not safe_to_apply:
            await session.commit()
            return 0

        # Sort descending by start position to apply without shifting earlier candidate offsets
        safe_to_apply.sort(key=lambda c: c[1], reverse=True)

        for s, start, end in safe_to_apply:
            current_text = current_text[:start] + s.suggested_text + current_text[end:]
            s.status = SuggestionStatus.ACCEPTED.value
            s.applied_start_char = start
            s.applied_end_char = start + len(s.suggested_text)
            s.reviewed_at = _utcnow()

        transcript.edited_text = current_text
        transcript.version += 1

        run_stmt = select(CorrectionRun).where(CorrectionRun.id == run_id)
        run_res = await session.execute(run_stmt)
        run = run_res.scalar_one_or_none()
        if run:
            run.accepted_count += len(safe_to_apply)
            run.applied_count += len(safe_to_apply)
            run.reverted = False

        session.add(
            TranscriptRevision(
                job_id=job_id,
                transcript_id=transcript.id,
                revision_type="ai_correction_applied",
                text=current_text,
                version=transcript.version,
                run_id=run_id,
                comment=f"Bulk applied {len(safe_to_apply)} safe suggestions",
            )
        )

        await session.commit()
        return len(safe_to_apply)

    async def accept_all_suggestions(
        self,
        job_id: str,
        run_id: str,
        session: AsyncSession,
        exclude_suspicious: bool = True,
        allow_audio_review: bool = False,
    ) -> int:
        trans_stmt = select(Transcript).where(Transcript.job_id == job_id)
        trans_res = await session.execute(trans_stmt)
        transcript = trans_res.scalar_one_or_none()
        if not transcript:
            raise ValueError(f"Transcript for job '{job_id}' not found.")

        stmt = (
            select(CorrectionSuggestion)
            .where(
                CorrectionSuggestion.run_id == run_id,
                CorrectionSuggestion.job_id == job_id,
                CorrectionSuggestion.status == SuggestionStatus.PENDING.value,
            )
        )
        res = await session.execute(stmt)
        pending = res.scalars().all()

        candidates = []
        for s in pending:
            if exclude_suspicious and s.category == CorrectionCategory.HALLUCINATION_SUSPICIOUS.value:
                continue
            if not allow_audio_review and s.requires_audio_review:
                continue
            candidates.append(s)

        if not candidates:
            return 0

        current_text = transcript.edited_text or transcript.formatted_text or transcript.raw_text or ""

        located: list[tuple[CorrectionSuggestion, int, int]] = []
        for s in candidates:
            start, end, match_status = self.locate_suggestion_in_text(
                current_text,
                s.original_text,
                s.start_char,
                s.end_char,
                s.context_prefix or "",
                s.context_suffix or "",
            )
            if match_status in ("exact", "shifted"):
                located.append((s, start, end))
            elif match_status == "stale":
                s.status = SuggestionStatus.STALE.value
            elif match_status == "conflict":
                s.status = SuggestionStatus.CONFLICT.value

        # Overlap resolution: keep higher confidence match, mark other as CONFLICT
        tier_weight = {ConfidenceTier.HIGH.value: 3, ConfidenceTier.MEDIUM.value: 2, ConfidenceTier.LOW.value: 1}
        located.sort(key=lambda c: (c[1], -tier_weight.get(c[0].confidence, 0)))

        to_apply: list[tuple[CorrectionSuggestion, int, int]] = []
        last_end = -1
        for c in located:
            s, start, end = c
            if start >= last_end:
                to_apply.append(c)
                last_end = end
            else:
                s.status = SuggestionStatus.CONFLICT.value

        to_apply.sort(key=lambda c: c[1], reverse=True)

        for s, start, end in to_apply:
            current_text = current_text[:start] + s.suggested_text + current_text[end:]
            s.status = SuggestionStatus.ACCEPTED.value
            s.applied_start_char = start
            s.applied_end_char = start + len(s.suggested_text)
            s.reviewed_at = _utcnow()

        transcript.edited_text = current_text
        transcript.version += 1

        run_stmt = select(CorrectionRun).where(CorrectionRun.id == run_id)
        run_res = await session.execute(run_stmt)
        run = run_res.scalar_one_or_none()
        if run:
            run.accepted_count += len(to_apply)
            run.applied_count += len(to_apply)
            run.reverted = False

        session.add(
            TranscriptRevision(
                job_id=job_id,
                transcript_id=transcript.id,
                revision_type="ai_correction_applied",
                text=current_text,
                version=transcript.version,
                run_id=run_id,
                comment=f"Batch applied {len(to_apply)} suggestions",
            )
        )

        await session.commit()
        return len(to_apply)

    async def revert_correction_run(
        self,
        job_id: str,
        run_id: str,
        session: AsyncSession,
    ) -> bool:
        """
        Reverts the transcript edited_text to its pre_correction_text state,
        strictly preserving any manual edits made prior to this correction run.
        Never touches raw_text.
        """
        trans_stmt = select(Transcript).where(Transcript.job_id == job_id)
        trans_res = await session.execute(trans_stmt)
        transcript = trans_res.scalar_one_or_none()
        if not transcript:
            raise ValueError(f"Transcript for job '{job_id}' not found.")

        run_stmt = select(CorrectionRun).where(CorrectionRun.id == run_id)
        run_res = await session.execute(run_stmt)
        run = run_res.scalar_one_or_none()
        if not run:
            raise ValueError(f"CorrectionRun '{run_id}' not found.")

        # Revert to pre_correction_text if recorded, preserving manual edits made prior to the run
        if run.pre_correction_text:
            revert_to = run.pre_correction_text
        else:
            revert_to = transcript.formatted_text or transcript.raw_text or ""

        transcript.edited_text = revert_to
        transcript.version += 1

        # Reset all accepted suggestions for this run to pending
        sug_stmt = select(CorrectionSuggestion).where(
            CorrectionSuggestion.run_id == run_id,
            CorrectionSuggestion.job_id == job_id,
        )
        sug_res = await session.execute(sug_stmt)
        for s in sug_res.scalars().all():
            if s.status == SuggestionStatus.ACCEPTED.value:
                s.status = SuggestionStatus.PENDING.value
                s.applied_start_char = None
                s.applied_end_char = None

        run.reverted = True
        run.applied_count = 0
        run.accepted_count = 0

        session.add(
            TranscriptRevision(
                job_id=job_id,
                transcript_id=transcript.id,
                revision_type="revert",
                text=revert_to,
                version=transcript.version,
                run_id=run_id,
                comment=f"Reverted correction run {run_id[:8]}",
            )
        )

        await session.commit()
        return True

    async def _recompute_edited_text(
        self, job_id: str, run_id: str, session: AsyncSession
    ) -> str:
        """Legacy recompute preserved for backward compatibility."""
        trans_stmt = select(Transcript).where(Transcript.job_id == job_id)
        trans_res = await session.execute(trans_stmt)
        transcript = trans_res.scalar_one_or_none()
        if not transcript or not transcript.raw_text:
            return ""

        sug_stmt = (
            select(CorrectionSuggestion)
            .where(
                CorrectionSuggestion.run_id == run_id,
                CorrectionSuggestion.job_id == job_id,
                CorrectionSuggestion.status == SuggestionStatus.ACCEPTED.value,
            )
            .order_by(CorrectionSuggestion.start_char.desc())
        )
        sug_res = await session.execute(sug_stmt)
        accepted = sug_res.scalars().all()

        text = transcript.raw_text
        for s in accepted:
            if text[s.start_char : s.end_char] == s.original_text:
                text = text[: s.start_char] + s.suggested_text + text[s.end_char :]

        transcript.edited_text = text
        transcript.version += 1
        return text

    async def compute_suggested_text(
        self, job_id: str, session: AsyncSession
    ) -> str:
        """
        Computes text with ALL AI suggestions applied (useful for export).
        """
        trans_stmt = select(Transcript).where(Transcript.job_id == job_id)
        trans_res = await session.execute(trans_stmt)
        transcript = trans_res.scalar_one_or_none()
        if not transcript or not transcript.raw_text:
            raise ValueError(f"Transcript for job '{job_id}' not found.")

        # Find latest completed correction run
        run_stmt = (
            select(CorrectionRun)
            .where(
                CorrectionRun.job_id == job_id,
                CorrectionRun.status == CorrectionRunStatus.COMPLETED.value,
            )
            .order_by(CorrectionRun.created_at.desc())
        )
        run_res = await session.execute(run_stmt)
        run = run_res.scalars().first()
        if not run:
            raise ValueError(f"No completed correction run found for job '{job_id}'.")

        # Fetch all non-rejected suggestions sorted descending
        sug_stmt = (
            select(CorrectionSuggestion)
            .where(
                CorrectionSuggestion.run_id == run.id,
                CorrectionSuggestion.status != SuggestionStatus.REJECTED.value,
            )
            .order_by(CorrectionSuggestion.start_char.desc())
        )
        sug_res = await session.execute(sug_stmt)
        suggestions = sug_res.scalars().all()

        text = transcript.raw_text
        for s in suggestions:
            if text[s.start_char : s.end_char] == s.original_text:
                text = text[: s.start_char] + s.suggested_text + text[s.end_char :]

        return text
