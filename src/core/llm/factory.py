import os
from typing import List
from core.llm.clients import LLMClient, OpenAIClient
from core.llm.config import ModelConfig, ModelEntry, ProviderConfig


def load_keys(provider: ProviderConfig) -> List[str]:
    raw = os.environ.get(provider.keys_env, "")
    keys = [k.strip() for k in raw.split(",") if k.strip()]
    if not keys:
        raise ValueError(f"No keys in .env variable {provider.keys_env}")
    return keys


def find_provider(config: ModelConfig, api_url: str) -> ProviderConfig:
    for provider in config.providers:
        if provider.api_url.rstrip("/") == api_url.rstrip("/"):
            return provider
    raise ValueError(f"No provider with URL {api_url} in models.json")


def find_provider_by_name(config: ModelConfig, name: str) -> ProviderConfig:
    for provider in config.providers:
        if provider.name == name:
            return provider
    raise ValueError(f"No provider with name {name} in models.json")


def find_entry(provider: ProviderConfig, model_name: str) -> ModelEntry:
    for entry in provider.models:
        if entry.id == model_name:
            return entry
    return ModelEntry(id=model_name)


def init_client(
    provider: ProviderConfig, entry: ModelEntry, max_attempts: int,
    timeout: float
) -> OpenAIClient:
    return OpenAIClient(
        api_url=provider.api_url,
        api_keys=load_keys(provider),
        model_name=entry.id,
        max_attempts=max_attempts,
        params=entry.params,
        timeout=timeout,
        requests_per_minute=(
            entry.requests_per_minute or provider.requests_per_minute)
    )


def init_model(
    api_url: str,
    model_name: str,
    config: ModelConfig,
    benchmark: str | None = None,
    timeout: float = 60.0
) -> LLMClient:
    provider = find_provider(config, api_url)
    entry = find_entry(provider, model_name)

    if benchmark is None:
        return init_client(provider, entry, 4, timeout)
    model = init_client(provider, entry, 2, timeout)
    fallbacks: List[LLMClient] = []
    for ref in config.fallbacks.get(benchmark, []):
        if ref.provider == provider.name and ref.model == entry.id:
            continue
        ref_provider = find_provider_by_name(config, ref.provider)
        ref_entry = find_entry(ref_provider, ref.model)
        try:
            fallbacks.append(
                init_client(ref_provider, ref_entry, 2, timeout)
            )
        except ValueError:
            continue

    if fallbacks:
        return model.with_fallbacks(fallbacks)
    return model
