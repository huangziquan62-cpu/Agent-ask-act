import argparse
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from typing_extensions import TypedDict

from ..domain import Event
from . import store


class SearchResult(TypedDict):
    events: list[Event]


class UpdateResult(TypedDict):
    event: Event


def create_server(path: Path) -> FastMCP:
    server = FastMCP("Ask or Act Calendar", log_level="WARNING")

    @server.tool()
    def search_events(date: str, title: str) -> SearchResult:
        """Find events with the exact title starting on the Asia/Shanghai date (YYYY-MM-DD)."""
        return {"events": store.search_events(path, date, title)}

    @server.tool()
    def update_event(event_id: str, new_start: str) -> UpdateResult:
        """Move an event to an Asia/Shanghai start time (YYYY-MM-DDTHH:MM), preserving duration."""
        return {"event": store.update_event(path, event_id, new_start)}

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve a trial calendar over MCP stdio")
    parser.add_argument("database", type=Path)
    args = parser.parse_args()
    create_server(args.database).run(transport="stdio")


if __name__ == "__main__":
    main()
