import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.exceptions import McpError
from mcp.types import TextContent


class CalendarClient:
    def __init__(self, session: ClientSession) -> None:
        self._session = session

    async def list_tools(self) -> list[dict[str, Any]]:
        catalog = await self._session.list_tools()
        return [
            {"name": tool.name, "description": tool.description, "inputSchema": tool.inputSchema}
            for tool in catalog.tools
        ]

    async def call(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        try:
            result = await self._session.call_tool(name, arguments=args)
        except McpError as error:
            return {"error": str(error)}
        if result.isError:
            message = "\n".join(item.text for item in result.content if isinstance(item, TextContent))
            return {"error": message or "Calendar tool failed"}
        if result.structuredContent is None:
            return {"error": "Calendar tool returned no structured result"}
        return result.structuredContent


@asynccontextmanager
async def connect(path: Path) -> AsyncIterator[CalendarClient]:
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-B", "-m", "ask_or_act.calendar.server", str(path.resolve())],
        cwd=Path(__file__).resolve().parents[2],
    )
    async with stdio_client(parameters) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield CalendarClient(session)
