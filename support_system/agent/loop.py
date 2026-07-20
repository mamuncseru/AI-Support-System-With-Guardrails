"""The agentic loop: tool phase until the model stops calling tools, then a
structured synthesis call that yields the final AgentAnswer."""

import time
from dataclasses import dataclass, field

from support_system.agent.client import Usage, _block_attr
from support_system.agent.schema import FINAL_ANSWER_SCHEMA, AgentAnswer, parse_final_answer
from support_system.tools import TOOL_DEFINITIONS, ToolExecutor

SYSTEM_PROMPT = """You are Nora, the support agent for Northwind Outfitters, an outdoor-gear retailer.

Ground rules:
- For any question about policies, timelines, fees, or procedures, call search_docs first — never answer policy questions from memory.
- When the customer mentions an order ID (ORD-XXXX), call lookup_order before discussing the order.
- When an issue needs human follow-up (complaints, disputes, carrier investigations, warranty claims), call create_ticket with a clear summary.
- Be concise, warm, and concrete: quote exact timelines, fees, and steps from the documentation.
- Never invent order data, policies, or ticket numbers. If the documentation does not cover something, say so.
- Personal data in messages appears as placeholders like [EMAIL_1]; refer to them as given, never guess the real values."""

SYNTHESIS_INSTRUCTION = (
    "Now produce your final reply to the customer as JSON. Set `confidence` to "
    "your honest estimate (0-1) that the answer is correct and fully grounded "
    "in the tool results. List in `sources` every chunk_id, order ID, or ticket "
    "ID you relied on. Set `needs_human` to true only if a human must take over."
)


@dataclass
class ToolCallRecord:
    name: str
    input: dict
    is_error: bool
    duration_ms: float
    result_preview: str


@dataclass
class AgentResult:
    answer: AgentAnswer
    tool_calls: list[ToolCallRecord] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    iterations: int = 0
    model: str = ""
    api_calls: int = 0


class SupportAgent:
    def __init__(self, client, executor: ToolExecutor, max_tool_iterations: int = 6):
        self.client = client
        self.executor = executor
        self.max_tool_iterations = max_tool_iterations

    def handle(self, message_text: str, history: list | None = None) -> AgentResult:
        messages: list = list(history or [])
        messages.append({"role": "user", "content": message_text})

        result = AgentResult(answer=None, model=getattr(self.client, "model", ""))

        for _ in range(self.max_tool_iterations):
            response = self.client.create(
                system=SYSTEM_PROMPT, messages=messages, tools=TOOL_DEFINITIONS
            )
            result.api_calls += 1
            result.iterations += 1
            _accumulate(result.usage, response.usage)

            if response.stop_reason != "tool_use":
                messages.append({"role": "assistant", "content": response.content})
                break

            messages.append({"role": "assistant", "content": response.content})
            tool_results = []
            for block in response.content:
                if _block_attr(block, "type") != "tool_use":
                    continue
                name = _block_attr(block, "name")
                tool_input = _block_attr(block, "input", {}) or {}
                started = time.perf_counter()
                tool_result = self.executor.execute(name, dict(tool_input))
                duration_ms = (time.perf_counter() - started) * 1000
                result.tool_calls.append(
                    ToolCallRecord(
                        name=name,
                        input=dict(tool_input),
                        is_error=tool_result.is_error,
                        duration_ms=round(duration_ms, 2),
                        result_preview=tool_result.content[:400],
                    )
                )
                entry = {
                    "type": "tool_result",
                    "tool_use_id": _block_attr(block, "id"),
                    "content": tool_result.content,
                }
                if tool_result.is_error:
                    entry["is_error"] = True
                tool_results.append(entry)
            messages.append({"role": "user", "content": tool_results})

        # Synthesis: no tools, structured output only.
        messages.append({"role": "user", "content": SYNTHESIS_INSTRUCTION})
        final = self.client.create(
            system=SYSTEM_PROMPT, messages=messages, output_schema=FINAL_ANSWER_SCHEMA
        )
        result.api_calls += 1
        _accumulate(result.usage, final.usage)

        final_text = next(
            (_block_attr(b, "text") for b in final.content if _block_attr(b, "type") == "text"),
            "",
        )
        result.answer = parse_final_answer(final_text)
        return result


def _accumulate(total: Usage, usage) -> None:
    total.input_tokens += getattr(usage, "input_tokens", 0) or 0
    total.output_tokens += getattr(usage, "output_tokens", 0) or 0
    total.cache_creation_input_tokens += getattr(usage, "cache_creation_input_tokens", 0) or 0
    total.cache_read_input_tokens += getattr(usage, "cache_read_input_tokens", 0) or 0
