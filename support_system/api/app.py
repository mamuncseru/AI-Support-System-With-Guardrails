"""FastAPI backend for the support system.

Run locally:  uvicorn support_system.api.app:app --reload
The app factory accepts an injected ChatService so tests and evals can run
against an in-memory store.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, EmailStr, Field

from support_system.service import ChatOutcome, ChatService

# -- request / response models ----------------------------------------------


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    session_id: str | None = None
    customer_email: EmailStr | None = None


class ChatResponse(BaseModel):
    reply: str
    blocked: bool
    escalated: bool
    review_id: int | None
    confidence: float | None
    sources: list[str]
    ticket_ids: list[str]
    trace_id: str
    cost_usd: float
    input_tokens: int
    output_tokens: int

    @classmethod
    def from_outcome(cls, outcome: ChatOutcome) -> "ChatResponse":
        return cls(**outcome.__dict__)


class ResolveRequest(BaseModel):
    resolved_by: str = Field(min_length=1)
    resolution: str = Field(min_length=1)


class HealthResponse(BaseModel):
    status: str
    live: bool
    model: str
    docs_chunks: int


# -- app factory --------------------------------------------------------------


def create_app(service: ChatService | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.service = service if service is not None else ChatService()
        yield

    app = FastAPI(title="Northwind Support API", version="0.1.0", lifespan=lifespan)

    def svc() -> ChatService:
        return app.state.service

    @app.get("/health", response_model=HealthResponse)
    def health():
        s = svc()
        return HealthResponse(
            status="ok",
            live=s.settings.live,
            model=getattr(s.client, "model", "unknown"),
            docs_chunks=len(s.kb.chunks),
        )

    @app.post("/chat", response_model=ChatResponse)
    def chat(request: ChatRequest):
        outcome = svc().handle_message(
            message=request.message,
            session_id=request.session_id,
            customer_email=request.customer_email,
        )
        return ChatResponse.from_outcome(outcome)

    @app.get("/tickets")
    def list_tickets(status: str | None = Query(default=None)):
        return svc().store.list_tickets(status=status)

    @app.get("/tickets/{ticket_id}")
    def get_ticket(ticket_id: str):
        ticket = svc().store.get_ticket(ticket_id)
        if ticket is None:
            raise HTTPException(status_code=404, detail="ticket not found")
        return ticket

    @app.get("/review-queue")
    def list_review_queue(status: str | None = Query(default="open")):
        return svc().store.list_review_queue(status=status)

    @app.get("/review-queue/{review_id}")
    def get_review_item(review_id: int):
        item = svc().store.get_review_item(review_id)
        if item is None:
            raise HTTPException(status_code=404, detail="review item not found")
        return item

    @app.post("/review-queue/{review_id}/resolve")
    def resolve_review_item(review_id: int, request: ResolveRequest):
        item = svc().store.get_review_item(review_id)
        if item is None:
            raise HTTPException(status_code=404, detail="review item not found")
        if item["status"] != "open":
            raise HTTPException(status_code=409, detail="review item already resolved")
        return svc().store.resolve_review_item(
            review_id, resolved_by=request.resolved_by, resolution=request.resolution
        )

    @app.get("/traces")
    def list_traces(limit: int = Query(default=50, ge=1, le=500)):
        return [
            {
                "trace_id": t["trace_id"],
                "started_at": t["started_at"],
                "duration_ms": t["duration_ms"],
                "blocked": t["blocked"],
                "escalated": t["escalated"],
                "confidence": t["confidence"],
                "cost_usd": t["cost_usd"],
                "input_tokens": t["input_tokens"],
                "output_tokens": t["output_tokens"],
            }
            for t in svc().store.list_traces(limit=limit)
        ]

    @app.get("/traces/{trace_id}")
    def get_trace(trace_id: str):
        trace = svc().store.get_trace(trace_id)
        if trace is None:
            raise HTTPException(status_code=404, detail="trace not found")
        return trace

    return app


app = create_app()
