from typing import List, Tuple, Dict, Any, cast
from dataclasses import dataclass
from abc import ABC, abstractmethod
import logging
import time
import openai
from openai import OpenAI
from openai.types.chat import ChatCompletionMessageParam
from core.llm.messages import Message


logger = logging.getLogger(__name__)


@dataclass
class LLMResponse:
    text: str
    input_tokens: int
    output_tokens: int
    request_time_ms: float
    retries: int
    finish_reason: str = ""

    @property
    def requests(self) -> int:
        return self.retries + 1


class LLMError(Exception):
    def __init__(self, message: str, attempts: int = 0) -> None:
        super().__init__(message)
        self.attempts = attempts


class LLMClient(ABC):
    model_name: str
    api_url: str

    @abstractmethod
    def generate(
        self,
        messages: List[Message],
        stop: List[str] | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        """Send the messages and return the response with metrics"""

    def with_fallbacks(
        self,
        fallbacks: List["LLMClient"],
        exceptions_to_handle: Tuple[type[Exception], ...] = (LLMError,),
    ) -> "FallbackClient":
        return FallbackClient([self, *fallbacks], exceptions_to_handle)


class OpenAIClient(LLMClient):
    def __init__(
        self,
        api_url: str,
        api_keys: List[str],
        model_name: str,
        max_attempts: int = 4,
        max_output_tokens: int = 1024,
        temperature: float = 0.0,
        params: Dict[str, Any] | None = None,
        timeout: float = 60.0,
        requests_per_minute: float | None = None,
    ) -> None:
        if not api_keys:
            raise ValueError("Must have at least one API key")
        self.api_url = api_url
        self.model_name = model_name
        self.max_attempts = max_attempts
        self.max_output_tokens = max_output_tokens
        self.temperature = temperature
        self.params = params or {}
        self._clients = [
            OpenAI(
                base_url=api_url, api_key=key, max_retries=0, timeout=timeout
            )
            for key in api_keys
        ]
        self._last_request = [0.0] * len(self._clients)
        self._key_index = 0
        self._min_interval = (
            60.0 / requests_per_minute if requests_per_minute else 0.0
        )

    def _rotate_key(self) -> None:
        self._key_index = (self._key_index + 1) % len(self._clients)

    def _remove_key(self) -> None:
        self._clients.pop(self._key_index)
        self._last_request.pop(self._key_index)
        if self._clients:
            self._key_index %= len(self._clients)

    def _wait(self, attempt: int) -> None:
        if attempt < self.max_attempts - 1:
            time.sleep(2**attempt)

    def _throttle(self) -> None:
        self._key_index = min(
            range(len(self._clients)), key=lambda i: self._last_request[i]
        )
        elapsed = time.monotonic() - self._last_request[self._key_index]
        if elapsed < self._min_interval:
            time.sleep(self._min_interval - elapsed)
        self._last_request[self._key_index] = time.monotonic()

    def generate(
        self,
        messages: List[Message],
        stop: List[str] | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        start = time.perf_counter()
        last_error: Exception | None = None
        for attempt in range(self.max_attempts):
            self._throttle()
            client = self._clients[self._key_index]
            try:
                response = client.chat.completions.create(
                    model=self.model_name,
                    messages=cast(
                        List[ChatCompletionMessageParam],
                        [m.to_dict() for m in messages],
                    ),
                    stop=stop,
                    max_tokens=max_tokens or self.max_output_tokens,
                    temperature=self.temperature,
                    extra_body=self.params,
                )
            except openai.RateLimitError as e:
                logger.warning(
                    "%s: rate limit on key %d",
                    self.model_name,
                    self._key_index,
                )
                last_error = e
                self._rotate_key()
                self._wait(attempt)
                continue
            except openai.AuthenticationError as e:
                logger.warning(
                    "%s: bad key %d removed", self.model_name, self._key_index
                )
                last_error = e
                self._remove_key()
                if not self._clients:
                    raise LLMError(
                        f"{self.model_name}: all keys are bad", attempt + 1
                    )
                continue
            except (
                openai.APIConnectionError,
                openai.APITimeoutError,
                openai.InternalServerError,
            ) as e:
                logger.warning("%s: %s", self.model_name, e)
                last_error = e
                self._wait(attempt)
                continue
            except openai.APIError as e:
                logger.error("%s: %s", self.model_name, e)
                raise LLMError(f"{self.model_name}: {e}", attempt + 1)
            if not response.choices:
                logger.warning("%s: empty response", self.model_name)
                last_error = ValueError("empty response")
                self._wait(attempt)
                continue
            choice = response.choices[0]
            text = choice.message.content or ""
            usage = response.usage
            if usage:
                input_tokens = usage.prompt_tokens
                output_tokens = usage.completion_tokens
            else:
                input_tokens = sum(len(m.content) for m in messages) // 4
                output_tokens = len(text) // 4
            elapsed_ms = (time.perf_counter() - start) * 1000
            return LLMResponse(
                text=text,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                request_time_ms=elapsed_ms,
                retries=attempt,
                finish_reason=choice.finish_reason or "",
            )
        raise LLMError(
            f"{self.max_attempts} attempts failed: {last_error}",
            attempts=self.max_attempts,
        )


class FallbackClient(LLMClient):
    def __init__(
        self,
        clients: List[LLMClient],
        exceptions_to_handle: Tuple[type[Exception], ...] = (LLMError,),
    ) -> None:
        if not clients:
            raise ValueError("Must have at least one client")
        self.clients = clients
        self.exceptions_to_handle = exceptions_to_handle
        self.api_url = clients[0].api_url
        self.model_name = clients[0].model_name

    def generate(
        self,
        messages: List[Message],
        stop: List[str] | None = None,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        start = time.perf_counter()
        failed_attempts = 0
        errors: List[str] = []
        for client in self.clients:
            try:
                response = client.generate(messages, stop, max_tokens)
            except self.exceptions_to_handle as e:
                logger.warning("fallback: %s failed", client.model_name)
                failed_attempts += getattr(e, "attempts", 1)
                errors.append(f"{client.model_name}: {e}")
                continue
            self.api_url = client.api_url
            self.model_name = client.model_name
            response.retries += failed_attempts
            response.request_time_ms = (time.perf_counter() - start) * 1000
            return response
        raise LLMError(
            "All clients failed: " + "; ".join(errors), failed_attempts
        )
