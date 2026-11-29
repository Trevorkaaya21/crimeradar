"""AI trip assistant with its number checker. Free and local: the model runs in Ollama on the
server (or templates are used); questions and locations are never stored or sent to an AI company."""

from __future__ import annotations

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field

from ..assistant import llm
from ..assistant.service import answer
from ..scoring.routing import get_router
from .routes import LatLng, model_or_503

router = APIRouter(tags=["assistant"])


class AssistantRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    context: dict | None = Field(None, description="The `context` from the previous answer, for follow-ups")
    here: LatLng | None = Field(None, description="The person's location, only if they chose to share it")


@router.post("/assistant")
def ask(req: AssistantRequest, response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    here = (req.here.lat, req.here.lng) if req.here else None
    return answer(req.message.strip(), model_or_503(), get_router(), req.context, here)


@router.get("/assistant/status")
def status() -> dict:
    return {"model": llm.OLLAMA_MODEL if llm.available() else None, "llmAvailable": llm.available(),
            "writer": "model + number checker" if llm.available() else "templates"}
