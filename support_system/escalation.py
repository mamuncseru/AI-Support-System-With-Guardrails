"""Escalation policy: decide when a draft answer goes to the human-review queue."""

from dataclasses import dataclass, field

from support_system.agent.schema import AgentAnswer
from support_system.guardrails import GuardrailReport

SUSPICIOUS_INJECTION_FLOOR = 0.4


@dataclass(frozen=True)
class EscalationDecision:
    escalate: bool
    reasons: list[str] = field(default_factory=list)


class EscalationPolicy:
    def __init__(self, confidence_threshold: float = 0.55):
        self.confidence_threshold = confidence_threshold

    def decide(
        self, answer: AgentAnswer, guardrails: GuardrailReport | None = None
    ) -> EscalationDecision:
        reasons: list[str] = []
        if answer.needs_human:
            reasons.append("agent requested human takeover" + (f": {answer.reason}" if answer.reason else ""))
        if answer.confidence < self.confidence_threshold:
            reasons.append(
                f"confidence {answer.confidence:.2f} below threshold {self.confidence_threshold:.2f}"
            )
        if (
            guardrails is not None
            and not guardrails.blocked
            and guardrails.injection.score >= SUSPICIOUS_INJECTION_FLOOR
        ):
            reasons.append(
                f"suspicious injection signals (score {guardrails.injection.score})"
            )
        return EscalationDecision(escalate=bool(reasons), reasons=reasons)
