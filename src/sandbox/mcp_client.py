import asyncio
import shlex
import threading
from concurrent.futures import Future
from contextlib import AsyncExitStack
from typing import Any, Callable, Coroutine, TypeVar, List, Dict
from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client


T = TypeVar("T")
CONNECT_TIMEOUT = 30.0
LIST_TIMEOUT = 30.0
TOOL_TIMEOUT = 300.0


class MCPClient:
    def __init__(self) -> None:
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(
            target=self._loop.run_forever, daemon=True
        )
        self._thread.start()
        self._session: ClientSession | None = None
        self._ready = threading.Event()
        self._stop: asyncio.Event | None = None
        self._main: Future[None] | None = None

    def _run(self, coroutine: Coroutine[Any, Any, T],
             timeout: float) -> T:
        future: Future[T] = asyncio.run_coroutine_threadsafe(
            coroutine, self._loop
        )
        return future.result(timeout)

    @property
    def session(self) -> ClientSession:
        if self._session is None:
            raise RuntimeError("Not connected: call connect_*() first")
        return self._session

    async def _hold(self, transport: Any) -> None:
        self._stop = asyncio.Event()
        async with AsyncExitStack() as stack:
            streams = await stack.enter_async_context(transport)
            read, write = streams[0], streams[1]
            session = await stack.enter_async_context(
                ClientSession(read, write))
            await session.initialize()
            self._session = session
            self._ready.set()
            await self._stop.wait()

    def _connect(self, transport: Any, timeout: float) -> None:
        self._main = asyncio.run_coroutine_threadsafe(
            self._hold(transport), self._loop
        )
        while not self._ready.wait(0.1):
            if self._main.done():
                self._main.result()
            timeout -= 0.1
            if timeout <= 0:
                raise TimeoutError("The MCP server did not answer")

    def connect_stdio(self, command: str,
                      timeout: float = CONNECT_TIMEOUT) -> None:
        parts = shlex.split(command)
        params = StdioServerParameters(command=parts[0], args=parts[1:])
        self._connect(stdio_client(params), timeout)

    def connect_http(self, url: str,
                     timeout: float = CONNECT_TIMEOUT) -> None:
        self._connect(streamable_http_client(url), timeout)

    def list_tools(self) -> List[types.Tool]:
        return self._run(self.session.list_tools(), LIST_TIMEOUT).tools

    def list_resources(self) -> List[types.Resource]:
        result = self._run(self.session.list_resources(), LIST_TIMEOUT)
        return result.resources

    def list_prompts(self) -> List[types.Prompt]:
        return self._run(self.session.list_prompts(), LIST_TIMEOUT).prompts

    def call_tool(self, name: str, arguments: Dict[str, Any]) -> str:
        try:
            result = self._run(
                self.session.call_tool(name, arguments), TOOL_TIMEOUT)
        except Exception as e:
            return f"Error: tool {name} failed: {e}"
        text = "\n".join(
            c.text for c in result.content
            if isinstance(c, types.TextContent)
        )
        return f"Error: {text}" if result.is_error else text

    def read_resource(self, uri: str) -> str:
        try:
            result = self._run(self.session.read_resource(uri), LIST_TIMEOUT)
        except Exception as e:
            return f"Error: resource {uri} failed: {e}"
        return "\n".join(
            c.text for c in result.contents
            if isinstance(c, types.TextResourceContents)
        )

    def get_prompt(self, name: str,
                   arguments: Dict[str, str] | None = None) -> str:
        try:
            result = self._run(
                self.session.get_prompt(name, arguments or {}),
                LIST_TIMEOUT
            )
        except Exception as e:
            return f"Error: prompt {name} failed {e}"
        lines = []
        for message in result.messages:
            content = message.content
            text = (
                content.text
                if isinstance(content, types.TextContent)
                else str(content)
            )
            lines.append(f"[{message.role}] {text}")
        return "\n".join(lines)

    def close(self) -> None:
        if self._stop is not None and self._main is not None:
            self._loop.call_soon_threadsafe(self._stop.set)
            self._main.result(CONNECT_TIMEOUT)
        self._loop.call_soon_threadsafe(self._loop.stop)
        self._thread.join(5)


def make_tool_function(
        name: str, params: List[str],
        call: Callable[[str, Dict[str, Any]], str]) -> Callable[..., str]:
    def tool(*args: Any, **kwargs: Any) -> str:
        if len(args) > len(params):
            raise TypeError(
                f"{name}() takes at most {len(params)} arguments"
            )
        arguments = dict(zip(params, args))
        arguments.update(kwargs)
        return call(name, arguments)

    tool.__name__ = name
    return tool
