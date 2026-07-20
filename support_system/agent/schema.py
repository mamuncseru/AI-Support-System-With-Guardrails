"""Structured final-answer contract shared by the live and scripted clients."""

import json

from pydantic import BaseModel, Field, ValidationError


class AgentAnswer(BaseModel):
    answer: str = Field(description="The reply shown to the customer.")
    confidence: float = Field(ge=0.0, le=1.0, description="Self-assessed confidence that the answer is correct and grounded.")
    sources: list[str] = Field(default_factory=list, description="Chunk IDs, order IDs, or ticket IDs the answer is based on.")
    needs_human: bool = Field(default=False, description="True when a human must take over regardless of confidence.")
    reason: str | None = Field(default=None, description="Short justification for the confidence level or the escalation.")


FINAL_ANSWER_SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "confidence": {"type": "number"},
        "sources": {"type": "array", "items": {"type": "string"}},
        "needs_human": {"type": "boolean"},
        "reason": {"type": ["string", "null"]},
    },
    "required": ["answer", "confidence", "sources", "needs_human", "reason"],
    "additionalProperties": False,
}

FALLBACK_ANSWER = AgentAnswer(
    answer=(
        "I wasn't able to put together a reliable answer for this one, so I'm "
        "passing it to a human colleague who will follow up with you."
    ),
    confidence=0.0,
    sources=[],
    needs_human=True,
    reason="final answer failed validation",
)


def parse_final_answer(text: str) -> AgentAnswer:
    try:
        data = json.loads(text)
        if isinstance(data, dict):
            data.setdefault("confidence", min(1.0, max(0.0, data.get("confidence", 0.0))))
            data["confidence"] = min(1.0, max(0.0, float(data["confidence"])))
        return AgentAnswer.model_validate(data)
    except (json.JSONDecodeError, ValidationError, TypeError, ValueError):
        return FALLBACK_ANSWER.model_copy()
