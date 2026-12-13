from typing import List, Any, Dict
from pathlib import Path
from pydantic import BaseModel, Field, ConfigDict, model_validator


CONFIG_PATH = (
    Path(__file__).resolve().parents[3] / "configs" / "models.json"
)


class ModelEntry(BaseModel):
    id: str
    params: Dict[str, Any] = Field(
        default_factory=dict,
        description="Extra request parameters, e.g. reasoning_effort"
    )
    requests_per_minute: float | None = None


class ProviderConfig(BaseModel):
    name: str
    api_url: str
    keys_env: str = Field(
        ..., description="Name of the .env variable with the API keys"
    )
    models: List[ModelEntry] = Field(default_factory=list)
    requests_per_minute: float | None = Field(
        default=None, description="Free-tier request limit for each key"
    )


class ModelRef(BaseModel):
    provider: str
    model: str


class ModelConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")  # to forbid spelling mistakes
    providers: List[ProviderConfig]
    fallbacks: Dict[str, List[ModelRef]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_fallbacks(self) -> "ModelConfig":
        known = {(p.name, m.id) for p in self.providers for m in p.models}
        for benchmark, refs in self.fallbacks.items():
            for ref in refs:
                if (ref.provider, ref.model) not in known:
                    raise ValueError(
                        f"fallbacks.{benchmark}: unknown model "
                        f"{ref.provider}/{ref.model}"
                    )
        return self


def load_model_config(path: Path) -> ModelConfig:
    return ModelConfig.model_validate_json(path.read_text())
