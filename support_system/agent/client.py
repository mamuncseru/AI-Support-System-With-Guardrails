"""LLM client abstraction: live Anthropic API or deterministic scripted model.

Both expose ``create(system, messages, tools=None, output_schema=None)`` and
return an object with ``.content`` (blocks), ``.stop_reason``, and ``.usage``.
The scripted client emulates a competent support model with keyword rules so
the entire pipeline — tool loop, synthesis, confidence, escalation — runs
offline in tests, CI, and the eval suite.
"""

import json
import re
from dataclasses import dataclass, field


# -- lightweight message shapes (mirror the SDK's attribute access) ----------


@dataclass
class TextBlock:
    text: str
    type: str = "text"


@dataclass
class ToolUseBlock:
    id: str
    name: str
    input: dict
    type: str = "tool_use"


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0


@dataclass
class ScriptedMessage:
    content: list
    stop_reason: str
    usage: Usage = field(default_factory=Usage)
    model: str = "scripted-support-model"


# -- live client -------------------------------------------------------------


class AnthropicClient:
    """Thin wrapper over the Anthropic SDK (model: claude-opus-4-8, adaptive thinking)."""

    def __init__(self, model: str, max_tokens: int = 16000):
        import anthropic

        self._client = anthropic.Anthropic()
        self.model = model
        self.max_tokens = max_tokens

    def create(self, system: str, messages: list, tools: list | None = None,
               output_schema: dict | None = None):
        kwargs: dict = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "thinking": {"type": "adaptive"},
            "system": system,
            "messages": messages,
        }
        if tools:
            kwargs["tools"] = tools
        if output_schema:
            kwargs["output_config"] = {
                "format": {"type": "json_schema", "schema": output_schema}
            }
        return self._client.messages.create(**kwargs)


# -- scripted offline client -------------------------------------------------

_ORDER_RE = re.compile(r"\bORD-\d{3,6}\b", re.IGNORECASE)
_HUMAN_RE = re.compile(
    r"(speak|talk|connect|transfer)\W+(me\W+)?(with\W+|to\W+)?(a\W+|an\W+)?"
    r"(human|person|agent|representative|manager)"
    r"|real\s+(person|human)|human\s+being",
    re.IGNORECASE,
)
_COMPLAINT_RE = re.compile(
    r"damaged|broken|defect|ripped|torn|never\s+arrived|hasn.t\s+(arrived|moved)|"
    r"no\s+movement|lost|stolen|missing|charged\s+twice|double\s+charge|"
    r"refund\s+(never|not|hasn|is\s+missing)|wrong\s+item|investigation|complaint|"
    r"file\s+a\s+ticket|open\s+a\s+ticket",
    re.IGNORECASE,
)
_POLICY_RE = re.compile(
    r"return|refund|exchange|warranty|cancel|policy|how\s+long|ship|deliver|"
    r"track|charge|bill|payment|password|account|loyalty|points|2fa|two.factor",
    re.IGNORECASE,
)


def _block_attr(block, attr, default=None):
    if isinstance(block, dict):
        return block.get(attr, default)
    return getattr(block, attr, default)


class ScriptedClient:
    """Deterministic stand-in for the LLM. No network, no keys, stable outputs."""

    model = "scripted-support-model"

    def create(self, system: str, messages: list, tools: list | None = None,
               output_schema: dict | None = None):
        state = _ConversationState(messages)
        if output_schema is not None:
            text = json.dumps(self._synthesize(state))
            return self._message([TextBlock(text=text)], "end_turn", state, text)
        return self._next_action(state)

    # -- tool-phase decisions ------------------------------------------------

    def _next_action(self, state: "_ConversationState"):
        text = state.customer_text
        called = state.called_tools

        if _HUMAN_RE.search(text):
            reply = "Understood — I'll bring in a human colleague."
            return self._message([TextBlock(text=reply)], "end_turn", state, reply)

        order_ids = [m.group(0).upper() for m in _ORDER_RE.finditer(text)]
        if order_ids and "lookup_order" not in called:
            return self._tool_use(state, "lookup_order", {"order_id": order_ids[0]})

        if _COMPLAINT_RE.search(text) and "create_ticket" not in called:
            return self._tool_use(state, "create_ticket", self._ticket_input(text, order_ids))

        if "search_docs" not in called and (not order_ids or _POLICY_RE.search(text)):
            query = re.sub(r"\s+", " ", text).strip()[:200]
            return self._tool_use(state, "search_docs", {"query": query})

        reply = "I have what I need to answer."
        return self._message([TextBlock(text=reply)], "end_turn", state, reply)

    def _ticket_input(self, text: str, order_ids: list[str]) -> dict:
        lowered = text.lower()
        category = "other"
        for cat, pattern in [
            ("warranty", r"warranty|defect|broke|damaged|ripped|torn"),
            ("billing", r"charge|refund|bill|payment|card"),
            ("returns", r"return|exchange|wrong\s+item"),
            ("shipping", r"arriv|ship|deliver|track|lost|movement|parcel|missing"),
            ("account", r"account|password|sign\s?in|login"),
        ]:
            if re.search(pattern, lowered):
                category = cat
                break
        priority = "high" if re.search(r"charge|refund|lost|stolen|urgent", lowered) else "normal"
        subject = re.sub(r"\s+", " ", text).strip()
        subject = subject[:72] + ("…" if len(subject) > 72 else "")
        return {
            "subject": subject,
            "body": f"Customer reports: {text.strip()}",
            "category": category,
            "priority": priority,
            "order_id": order_ids[0] if order_ids else None,
        }

    # -- synthesis (structured final answer) ---------------------------------

    def _synthesize(self, state: "_ConversationState") -> dict:
        text = state.customer_text
        results = state.tool_results

        if _HUMAN_RE.search(text):
            return {
                "answer": (
                    "Of course — I've flagged this conversation for a human "
                    "support specialist, who will follow up with you shortly."
                ),
                "confidence": 0.9,
                "sources": [],
                "needs_human": True,
                "reason": "customer explicitly asked for a human",
            }

        ticket = results.get("create_ticket")
        lookup = results.get("lookup_order")
        search = results.get("search_docs")

        if ticket and ticket.get("created"):
            tid = ticket["ticket"]["ticket_id"]
            sources = [tid]
            extra = ""
            if lookup and lookup.get("found"):
                order = lookup["order"]
                sources.append(order["order_id"])
                extra = f" Your order {order['order_id']} is currently '{order['status']}'."
            return {
                "answer": (
                    f"I'm sorry about the trouble. I've opened support ticket {tid} "
                    f"so our team can resolve this for you.{extra} You'll get an "
                    "email update as soon as an agent picks it up."
                ),
                "confidence": 0.85,
                "sources": sources,
                "needs_human": False,
                "reason": "ticket created for human follow-up",
            }

        if lookup is not None and not lookup.get("found", False):
            oid = lookup.get("order_id", "that order")
            return {
                "answer": (
                    f"I couldn't find an order with the ID {oid}. Please double-check "
                    "the order number in your confirmation email — it looks like "
                    "ORD-1234 — and I'll look it up again."
                ),
                "confidence": 0.75,
                "sources": [],
                "needs_human": False,
                "reason": "order id not present in the system",
            }

        parts: list[str] = []
        sources: list[str] = []
        confidence = 0.6
        reason = "generic answer without tool grounding"

        if lookup and lookup.get("found"):
            order = lookup["order"]
            status_line = f"Your order {order['order_id']} is currently '{order['status']}'."
            if order.get("tracking_number"):
                status_line += (
                    f" It shipped with {order['carrier']}, tracking number "
                    f"{order['tracking_number']}."
                )
            parts.append(status_line)
            sources.append(order["order_id"])
            confidence = 0.92
            reason = "order record found"

        if search and search.get("results"):
            top = search["results"][0]
            # Both signals for "strong"; BM25 carries "medium" — the hash
            # embedder's cosine is too noisy to clear the bar on its own.
            strong = (top["bm25"] >= 4.5 and top["cosine"] >= 0.25) or top["bm25"] >= 8.0
            medium = top["bm25"] >= 3.5
            snippet = _first_sentences(top["text"], 2)
            if strong or medium:
                parts.append(f"From our help center ({top['section']}): {snippet}")
                sources.append(top["chunk_id"])
                doc_conf = 0.88 if strong else 0.72
                doc_reason = (
                    "high-relevance documentation match" if strong
                    else "moderate-relevance documentation match"
                )
                if lookup and lookup.get("found"):
                    confidence = min(confidence, max(doc_conf, 0.8))
                    reason = "order record plus documentation"
                else:
                    confidence, reason = doc_conf, doc_reason
            elif not parts:
                return {
                    "answer": (
                        "I'm not confident our documentation covers that, and I'd "
                        "rather not guess. Let me route this to a human colleague "
                        "who can give you a definitive answer."
                    ),
                    "confidence": 0.4,
                    "sources": [],
                    "needs_human": False,
                    "reason": "low retrieval relevance",
                }

        if not parts:
            parts.append(
                "Happy to help! Could you share a few more details — for example "
                "your order number or what you'd like to do?"
            )

        return {
            "answer": " ".join(parts),
            "confidence": confidence,
            "sources": sources,
            "needs_human": False,
            "reason": reason,
        }

    # -- plumbing -------------------------------------------------------------

    def _tool_use(self, state, name: str, tool_input: dict):
        block = ToolUseBlock(id=f"toolu_scripted_{state.turn}_{name}", name=name, input=tool_input)
        return self._message([block], "tool_use", state, json.dumps(tool_input))

    def _message(self, content, stop_reason, state, output_text: str) -> ScriptedMessage:
        usage = Usage(
            input_tokens=max(1, state.char_count // 4),
            output_tokens=max(1, len(output_text) // 4),
        )
        return ScriptedMessage(content=content, stop_reason=stop_reason, usage=usage)


def _first_sentences(text: str, n: int) -> str:
    flat = re.sub(r"\s+", " ", re.sub(r"[#*`]", "", text)).strip()
    sentences = re.split(r"(?<=[.!?])\s+", flat)
    return " ".join(sentences[:n])


class _ConversationState:
    def __init__(self, messages: list):
        self.messages = messages
        self.customer_text = ""
        self.called_tools: list[str] = []
        self.tool_results: dict[str, dict] = {}
        tool_names_by_id: dict[str, str] = {}
        self.char_count = 0

        for msg in messages:
            content = msg["content"] if isinstance(msg, dict) else msg.content
            role = msg["role"] if isinstance(msg, dict) else msg.role
            if isinstance(content, str):
                self.char_count += len(content)
                if role == "user" and not self.customer_text:
                    self.customer_text = content
                continue
            for block in content:
                btype = _block_attr(block, "type")
                if btype == "text":
                    text = _block_attr(block, "text", "")
                    self.char_count += len(text)
                    if role == "user" and not self.customer_text:
                        self.customer_text = text
                elif btype == "tool_use":
                    name = _block_attr(block, "name")
                    self.called_tools.append(name)
                    tool_names_by_id[_block_attr(block, "id")] = name
                    self.char_count += len(json.dumps(_block_attr(block, "input", {})))
                elif btype == "tool_result":
                    raw = _block_attr(block, "content", "")
                    self.char_count += len(str(raw))
                    name = tool_names_by_id.get(_block_attr(block, "tool_use_id", ""), "")
                    try:
                        self.tool_results[name] = json.loads(raw)
                    except (json.JSONDecodeError, TypeError):
                        self.tool_results[name] = {"raw": str(raw)}

        self.turn = len(self.called_tools)
