from pathlib import Path
import json
from typing import Annotated, Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND_DIR / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(BACKEND_DIR.parent / ".env", BACKEND_DIR / ".env"), extra="ignore")

    # LLM
    llm_provider: Literal["anthropic", "ollama", "groq"] = "anthropic"
    anthropic_model: str = "claude-opus-5-5"
    router_effort: Literal["low", "medium", "high"] = "low"
    agent_effort: Literal["low", "medium", "high"] = "medium"
    ollama_model: str = "llama3.2"
    ollama_base_url: str = "http://localhost:11434"
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-120b"

    # Storage
    db_path: Path = DATA_DIR / "store.sqlite"
    checkpoint_path: Path = DATA_DIR / "checkpoints.sqlite"
    policies_dir: Path = DATA_DIR / "policies"

    # Retrieval
    use_embeddings: bool = True
    embedding_model: str = "BAAI/bge-small-en-v1.5"

    # Agent
    max_tool_rounds: int = 6
    history_turns: int = 8

    # Accepts a JSON list, a comma-separated list or a single URL; empty means the local defaults.
    cors_origins: Annotated[list[str], NoDecode] = ["http://localhost:3000", "http://127.0.0.1:3000"]

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_origins(cls, v):
        if isinstance(v, str):
            v = v.strip()
            if not v:
                return ["http://localhost:3000", "http://127.0.0.1:3000"]
            v = json.loads(v) if v.startswith("[") else v.split(",")
        # Browsers send the origin without a trailing slash, so "https://x.vercel.app/" would never match.
        return [o.strip().strip('"\'').rstrip("/") for o in v if o.strip()]


settings = Settings()
