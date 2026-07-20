"""Anthropic tool schemas for the support agent.

Descriptions state *when* to call each tool, not just what it does — trigger
conditions in the description measurably improve should-call rate.
"""

TOOL_DEFINITIONS = [
    {
        "name": "search_docs",
        "description": (
            "Search the Northwind Outfitters help-center knowledge base. Call this "
            "whenever the customer asks about policies, timelines, fees, or "
            "procedures (shipping, returns, refunds, billing, accounts, warranty, "
            "troubleshooting) before answering — never answer policy questions "
            "from memory."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Natural-language search query describing what the customer needs.",
                }
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "lookup_order",
        "description": (
            "Look up a customer order by its ID (format ORD-XXXX). Call this "
            "whenever the customer mentions a specific order number or asks about "
            "the status, tracking, or contents of their order."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "order_id": {
                    "type": "string",
                    "description": "The order ID, e.g. ORD-1002.",
                }
            },
            "required": ["order_id"],
            "additionalProperties": False,
        },
        "strict": True,
    },
    {
        "name": "create_ticket",
        "description": (
            "Create a support ticket for a human agent. Call this when the "
            "customer's issue needs human follow-up: complaints, refund disputes, "
            "carrier investigations, warranty claims, or anything the docs and "
            "order data cannot resolve. Summarize the issue clearly in the body."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "subject": {"type": "string", "description": "One-line issue summary."},
                "body": {
                    "type": "string",
                    "description": "Detailed description of the issue and what the customer needs.",
                },
                "category": {
                    "type": "string",
                    "enum": [
                        "shipping",
                        "returns",
                        "billing",
                        "account",
                        "warranty",
                        "other",
                    ],
                },
                "priority": {
                    "type": "string",
                    "enum": ["low", "normal", "high"],
                    "description": "Use 'high' only for time-sensitive or money-impacting issues.",
                },
                "order_id": {
                    "type": ["string", "null"],
                    "description": "Related order ID if the customer provided one.",
                },
            },
            "required": ["subject", "body", "category", "priority", "order_id"],
            "additionalProperties": False,
        },
        "strict": True,
    },
]
