"""Model factory. Claude by default; Ollama for free local development; Groq for a free hosted model.

Notes on the Claude settings:
- Claude Opus 5.5 always thinks (adaptive); `effort` is the dial. The router runs at low effort
  (it's a classification), the specialist agents at medium.
- Opus 5.5 rejects forced tool_choice, so structured output uses the JSON-schema mode
  (output_config.format) rather than a forced tool call.
- Server-side fallbacks (`fallbacks: "default"`) let the API retry on another model if a safety
  classifier declines a request, instead of the customer seeing an error.
"""

from functools import lru_cache
from typing import Literal

from langchain_core.language_models import BaseChatModel

from app.config import settings

Role = Literal["router", "agent"]


@lru_cache(maxsize=4)
def chat_model(role: Role = "agent") -> BaseChatModel:
    if settings.llm_provider == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(model=settings.ollama_model, base_url=settings.ollama_base_url, temperature=0)

    if settings.llm_provider == "groq":
        from langchain_groq import ChatGroq

        if not settings.groq_api_key:
            raise RuntimeError("LLM_PROVIDER=groq but GROQ_API_KEY is empty. Add it to .env.")
        return ChatGroq(model=settings.groq_model, api_key=settings.groq_api_key, temperature=0,
                        max_tokens=1024 if role == "router" else 4096, max_retries=2, timeout=60)

    from langchain_anthropic import ChatAnthropic

    return ChatAnthropic(
        model=settings.anthropic_model,
        max_tokens=4096 if role == "router" else 16000,
        reasoning_effort=settings.router_effort if role == "router" else settings.agent_effort,
        betas=["server-side-fallback-2026-07-01"],
        model_kwargs={"fallbacks": "default"},
        max_retries=2,
        timeout=120,
    )


def structured(model: BaseChatModel, schema):
    # JSON-schema mode avoids forced tool calls (Opus rejects them). Most Groq models don't support
    # json_schema, so Groq uses a tool call instead.
    method = "function_calling" if settings.llm_provider == "groq" else "json_schema"
    return model.with_structured_output(schema, method=method)


def text_of(content) -> str:
    """Claude returns a list of blocks (thinking, text, tool_use); Ollama returns a string."""
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
