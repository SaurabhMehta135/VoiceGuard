import os
from pathlib import Path
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, SecretStr, StringConstraints, model_validator

from .schemas import Model

ModelName = Annotated[
    str,
    StringConstraints(
        max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*(/[A-Za-z0-9][A-Za-z0-9_.-]*)*$"
    ),
]


def environment(model, mapping):
    return model.model_validate(
        {
            name: os.environ[env]
            for name, env in mapping.items()
            if env in os.environ and os.environ[env] != ""
        }
    )


class Settings(Model):
    database_path: Path = Path("runtime/voiceguard.db")
    workers: Annotated[int, Field(ge=1, le=32)] = 4
    queue_capacity: Annotated[int, Field(ge=1, le=1024)] = 32
    batch_size: Annotated[int, Field(ge=1, le=64)] = 16
    max_active: Annotated[int, Field(ge=1, le=1024)] = 128
    idle_seconds: Annotated[float, Field(gt=0, le=7200)] = 180
    reorder_window: Annotated[int, Field(ge=1, le=64)] = 16

    @model_validator(mode="after")
    def limits(self):
        if self.queue_capacity < self.workers:
            raise ValueError("AUDIT_QUEUE_SIZE must be at least AUDIT_WORKERS")
        return self

    @classmethod
    def load(cls):
        return environment(
            cls,
            {
                "database_path": "DATABASE_PATH",
                "workers": "AUDIT_WORKERS",
                "queue_capacity": "AUDIT_QUEUE_SIZE",
                "batch_size": "AUDIT_BATCH_SIZE",
                "max_active": "AUDIT_MAX_ACTIVE",
                "idle_seconds": "AUDIT_IDLE_SECONDS",
                "reorder_window": "AUDIT_REORDER_WINDOW",
            },
        )


class HostedSettings(Model):
    model_config = ConfigDict(hide_input_in_errors=True)

    enabled: bool = False
    provider: Literal["groq"] = "groq"
    model: ModelName | None = None
    key: SecretStr | None = None
    timeout: Annotated[float, Field(gt=0, le=60)] = 12
    concurrency: Annotated[int, Field(ge=1, le=16)] = 2
    max_requests: Annotated[int, Field(ge=1, le=1000)] = 25
    max_per_call: Annotated[int, Field(ge=1, le=5)] = 2
    retries: Annotated[int, Field(ge=0, le=4)] = 1
    max_input_bytes: Annotated[int, Field(ge=1024, le=65536)] = 12000
    max_output_tokens: Annotated[int, Field(ge=128, le=4096)] = 600
    sampling_rate: Annotated[float, Field(ge=0, le=1)] = 0.05
    seed: int = 37

    @model_validator(mode="after")
    def enabled_credentials(self):
        if self.enabled and (
            self.model is None or self.key is None or not self.key.get_secret_value().strip()
        ):
            raise ValueError("LLM_ENABLED requires LLM_MODEL and GROQ_API_KEY")
        return self

    @classmethod
    def load(cls):
        return environment(
            cls,
            {
                "enabled": "LLM_ENABLED",
                "provider": "LLM_PROVIDER",
                "model": "LLM_MODEL",
                "key": "GROQ_API_KEY",
                "timeout": "LLM_TIMEOUT_SECONDS",
                "concurrency": "LLM_MAX_CONCURRENCY",
                "max_requests": "LLM_MAX_REQUESTS_PER_RUN",
                "max_per_call": "LLM_MAX_REQUESTS_PER_CALL",
                "retries": "LLM_MAX_RETRIES",
                "max_input_bytes": "LLM_MAX_INPUT_BYTES",
                "max_output_tokens": "LLM_MAX_OUTPUT_TOKENS",
                "sampling_rate": "LLM_SAFE_CALL_SAMPLE_RATE",
                "seed": "LLM_SAMPLE_SEED",
            },
        )
