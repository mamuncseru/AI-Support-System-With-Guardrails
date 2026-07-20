"""Input guardrail pipeline: injection screening, then PII redaction.

Blocked messages never reach the model; passed messages are forwarded in
redacted form. The report carries everything the tracer and the API layer
need (scores, labels, entity counts) without leaking raw PII.
"""

from dataclasses import dataclass, field

from support_system.guardrails.injection import InjectionResult, detect_injection
from support_system.guardrails.pii import RedactionResult, redact_pii

BLOCKED_MESSAGE = (
    "I can't process that message. If you have a question about your order or "
    "our policies, please rephrase it and I'll be happy to help."
)


@dataclass(frozen=True)
class GuardrailReport:
    original_text: str
    safe_text: str                      # what the agent is allowed to see
    blocked: bool
    injection: InjectionResult
    redaction: RedactionResult
    notes: list[str] = field(default_factory=list)

    @property
    def pii_counts(self) -> dict[str, int]:
        return self.redaction.counts

    def summary(self) -> dict:
        """Persistence-safe view (no raw PII, no original text)."""
        return {
            "blocked": self.blocked,
            "injection_score": self.injection.score,
            "injection_labels": self.injection.labels,
            "pii_counts": self.pii_counts,
            "notes": self.notes,
        }


class Guardrails:
    def __init__(self, injection_block_threshold: float = 0.7):
        self.injection_block_threshold = injection_block_threshold

    def apply(self, text: str) -> GuardrailReport:
        injection = detect_injection(text)
        blocked = injection.flagged(self.injection_block_threshold)
        notes: list[str] = []
        if blocked:
            notes.append(
                f"blocked: injection score {injection.score} >= "
                f"{self.injection_block_threshold} ({', '.join(injection.labels)})"
            )
            redaction = RedactionResult(text="", entities=[])
            safe_text = ""
        else:
            if injection.score > 0:
                notes.append(f"injection signals below threshold: {injection.score}")
            redaction = redact_pii(text)
            safe_text = redaction.text
            if redaction.entities:
                notes.append(f"redacted PII: {redaction.counts}")
        return GuardrailReport(
            original_text=text,
            safe_text=safe_text,
            blocked=blocked,
            injection=injection,
            redaction=redaction,
            notes=notes,
        )
