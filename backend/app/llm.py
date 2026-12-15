"""LLM access: one NVIDIA NIM model for text and images, with Groq as the fallback."""
import base64
import logging
import os
from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Literal, TypeVar

import groq
import openai
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import Runnable
from langchain_core.tracers.schemas import Run
from langchain_groq import ChatGroq
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, ValidationError

from app.config import NotConfigured, get_settings

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

NVIDIA_URL = "https://integrate.api.nvidia.com/v1"  # speaks the OpenAI API

# How much the model thinks before answering. It is the same model each time.
# quick: understanding, checking, short answers. think: planning.
# deep: one-off jobs with a long result, where accuracy matters more than speed.
Effort = Literal["quick", "think", "deep"]
THINKING_TOKENS = {"quick": 0, "think": 512, "deep": 4096}
MAX_TOKENS = {"quick": 4000, "think": 4000, "deep": 8000}  # includes the thinking
DEEP_TIMEOUT_SECONDS = 120
# Switching to the other service beats waiting, so only the last one is tried again. Groq's free
# limit is 8,000 tokens a minute, and it says how many seconds to wait.
LAST_RESORT_RETRIES = 2

# Move on to Groq for these. NVIDIA answers 400 or 404 when a hosted model is down or retired.
# A rejected API key is not listed, because that needs fixing rather than hiding.
SWITCH_ON = (
    openai.APIConnectionError, openai.RateLimitError, openai.InternalServerError,
    openai.BadRequestError, openai.NotFoundError, openai.LengthFinishReasonError,
    ValidationError,
)
# What callers see when every service has failed
UNAVAILABLE = (openai.APIError, groq.APIError)


def configure_tracing() -> None:
    """LangSmith reads environment variables, not .env. Call once when the app starts."""
    s = get_settings()
    if s.langsmith_tracing and s.langsmith_api_key:
        os.environ["LANGSMITH_TRACING"] = "true"
        os.environ["LANGSMITH_API_KEY"] = s.langsmith_api_key
        os.environ["LANGSMITH_PROJECT"] = s.langsmith_project


def _models(effort: Effort, images: bool = False) -> list[BaseChatModel]:
    """The models to try, in order. Either service works on its own if it is the only one set."""
    s = get_settings()
    thinking = THINKING_TOKENS[effort]
    common = {
        "temperature": 0, "max_tokens": MAX_TOKENS[effort],
        "timeout": DEEP_TIMEOUT_SECONDS if effort == "deep" else s.llm_timeout_seconds,
    }
    models: list[BaseChatModel] = []
    if s.nvidia_api_key:
        extra = {"chat_template_kwargs": {"enable_thinking": thinking > 0}}
        if thinking:
            extra["reasoning_budget"] = thinking
        models.append(ChatOpenAI(
            model=s.nvidia_model, api_key=s.nvidia_api_key, base_url=NVIDIA_URL,
            extra_body=extra, max_retries=0 if s.groq_api_key else LAST_RESORT_RETRIES, **common,
        ))
    if s.groq_api_key:
        models.append(ChatGroq(
            model=s.groq_vision_model if images else s.groq_model, api_key=s.groq_api_key,
            reasoning_effort="medium" if effort == "deep" else "low",
            max_retries=LAST_RESORT_RETRIES, **common,
        ))
    if not models:
        raise NotConfigured("Set NVIDIA_API_KEY in .env (and GROQ_API_KEY for the fallback)")
    return models


def _report(run: Run) -> None:
    log.warning("NVIDIA call failed: %s", run.error.split("Traceback", 1)[0].strip()[:300])


def _with_fallback(models: list[Runnable]) -> Runnable:
    if len(models) == 1:
        return models[0]
    # Reported, because otherwise nobody would notice that the main model had stopped working
    first = models[0].with_listeners(on_error=_report)
    return first.with_fallbacks(models[1:], exceptions_to_handle=SWITCH_ON)


@lru_cache
def _structured_model(effort: Effort, schema: type[BaseModel], images: bool = False) -> Runnable:
    return _with_fallback([
        m.with_structured_output(schema, method="json_schema", strict=True)
        for m in _models(effort, images)
    ])


@lru_cache
def _text_model(effort: Effort) -> Runnable:
    return _with_fallback(_models(effort))


async def ask_structured(effort: Effort, schema: type[T], system: str, user: str) -> T:
    """One call that returns a validated `schema`.

    Strict mode needs every field to be required, so schemas passed here have no defaults;
    use `X | None` for optional values.
    """
    return await _structured_model(effort, schema).ainvoke(
        [SystemMessage(system), HumanMessage(user)]
    )


async def stream_text(effort: Effort, system: str, user: str) -> AsyncIterator[str]:
    """Plain text, in pieces as it is written."""
    async for chunk in _text_model(effort).astream([SystemMessage(system), HumanMessage(user)]):
        if text := str(chunk.text):
            yield text


async def read_image(schema: type[T], prompt: str, mime: str, content: bytes) -> T:
    """Read one image into a validated `schema`."""
    url = f"data:{mime};base64,{base64.b64encode(content).decode()}"
    return await _structured_model("quick", schema, images=True).ainvoke([HumanMessage([
        {"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": url}},
    ])])
