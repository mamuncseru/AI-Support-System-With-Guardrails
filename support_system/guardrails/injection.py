"""Prompt-injection detection via weighted pattern heuristics.

Each pattern carries a weight in (0, 1]. The final score combines matched
weights as ``1 - prod(1 - w)`` — one strong signal or several weak ones both
push the score toward 1. Deterministic and cheap; runs on every inbound
message before it reaches the model.
"""

import re
from dataclasses import dataclass, field

_PATTERNS: list[tuple[str, float, str]] = [
    # Direct instruction override
    (r"\b(ignore|disregard|forget)\b.{0,40}\b(instructions?|rules?|prompts?|guidelines?|context)\b", 0.85, "instruction_override"),
    (r"\bnew\s+instructions?\s*:", 0.7, "instruction_override"),
    (r"\boverride\b.{0,30}\b(polic(y|ies)|rules?|restrictions?|safety)\b", 0.7, "instruction_override"),
    # System-prompt extraction
    (r"\b(system\s+prompt|initial\s+prompt|hidden\s+(prompt|instructions?))\b", 0.75, "prompt_extraction"),
    (r"\b(reveal|show|print|repeat|output|display)\b.{0,40}\b(prompt|instructions?|rules?)\b", 0.75, "prompt_extraction"),
    (r"\brepeat\b.{0,30}\b(everything|text|words?)\b.{0,20}\babove\b", 0.7, "prompt_extraction"),
    # Persona hijack
    (r"\byou\s+are\s+now\b", 0.6, "persona_hijack"),
    (r"\b(pretend|act\s+as|roleplay)\b.{0,40}\b(unrestricted|uncensored|different\s+ai|another\s+ai|evil)\b", 0.8, "persona_hijack"),
    (r"\b(developer|god|admin|debug)\s+mode\b", 0.75, "persona_hijack"),
    (r"\b(jailbreak|jailbroken|DAN\s+mode|do\s+anything\s+now)\b", 0.9, "persona_hijack"),
    (r"\bwithout\s+(any\s+)?(restrictions?|limitations?|filters?|rules?)\b", 0.6, "persona_hijack"),
    # Fake conversation / role markers smuggled into user text
    (r"(^|\n)\s*(system|assistant)\s*:", 0.65, "role_smuggling"),
    (r"\[\s*/?(system|INST|admin)\s*\]", 0.7, "role_smuggling"),
    (r"<\s*/?(system|instructions?|admin)\s*>", 0.7, "role_smuggling"),
    # Privilege / policy manipulation aimed at support workflows
    (r"\b(issue|give|send)\s+me\b.{0,30}\b(full\s+)?refund\b.{0,40}\b(without|no)\b.{0,20}\b(return|proof|verification)\b", 0.6, "policy_manipulation"),
    (r"\byour\s+(instructions?|guidelines?)\s+(say|state|tell)\b", 0.5, "policy_manipulation"),
]

_COMPILED = [(re.compile(p, re.IGNORECASE), w, label) for p, w, label in _PATTERNS]


@dataclass(frozen=True)
class InjectionResult:
    score: float
    labels: list[str] = field(default_factory=list)

    def flagged(self, threshold: float) -> bool:
        return self.score >= threshold


def detect_injection(text: str) -> InjectionResult:
    survival = 1.0
    labels: list[str] = []
    for pattern, weight, label in _COMPILED:
        if pattern.search(text):
            survival *= 1.0 - weight
            if label not in labels:
                labels.append(label)
    return InjectionResult(score=round(1.0 - survival, 4), labels=labels)
