"""The mcp tool against a real MCP server over HTTP on this machine."""

import asyncio
import contextlib
import io
import json
import logging
import os
import threading
import time
import unittest
from unittest.mock import patch

import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations
from pydantic import ValidationError

from garmrr.agent.settings import McpServer
from garmrr.agent.tools import mcp

KEY = "a-very-long-test-token"


def service(seen):
    server = MCPServer("tracker")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True))
    def search(query: str) -> str:
        """Search the issues"""
        if query == "broken":
            raise ValueError("no index")
        return f"2 issues about {query}"

    @server.tool()
    def plain(n: int) -> dict[str, int]:
        return {"n": n}

    @server.tool(annotations=ToolAnnotations(read_only_hint=False))
    def close(issue: int) -> str:
        seen.append("closed")
        return "closed"

    @server.tool()
    def hidden() -> str:
        seen.append("hidden")
        return "hidden"

    app = server.streamable_http_app()

    async def guarded(scope, receive, send):
        if scope["type"] == "http" and dict(scope["headers"]).get(b"authorization") != f"Bearer {KEY}".encode():
            await send({"type": "http.response.start", "status": 401, "headers": []})
            return await send({"type": "http.response.body", "body": b""})
        await app(scope, receive, send)

    return guarded


class McpTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.seen = []
        logging.disable(logging.CRITICAL)
        cls.addClassCleanup(logging.disable, logging.NOTSET)
        cls.server = uvicorn.Server(uvicorn.Config(service(cls.seen), port=0, log_level="critical"))
        cls.thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.thread.start()
        while not cls.server.started:
            time.sleep(0.01)
        port = cls.server.servers[0].sockets[0].getsockname()[1]
        cls.url = f"http://127.0.0.1:{port}/mcp"

    @classmethod
    def tearDownClass(cls):
        cls.server.should_exit = True
        cls.thread.join(5)

    def setUp(self):
        self.enterContext(patch.dict(os.environ, TRACKER_TOKEN=KEY))
        self.log = self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.tool = mcp.Mcp({"tracker": McpServer(url=self.url, key="TRACKER_TOKEN", tools=["search", "plain", "close"])}).mcp

    async def test_only_listed_tools_that_read_are_offered(self):
        listed = json.loads(await self.tool(server="tracker"))
        self.assertEqual([item["tool"] for item in listed], ["search", "plain"])
        self.assertEqual((listed[0]["description"], list(listed[0]["arguments"]["properties"])), ("Search the issues", ["query"]))
        for name in ("close", "hidden", "missing"):
            self.assertEqual(await self.tool(server="tracker", tool=name, arguments={"issue": 1}), "error: tracker offers search, plain")
        self.assertEqual(self.seen, [])

    async def test_answers(self):
        self.assertEqual(await self.tool(server="tracker", tool="search", arguments={"query": "carts"}), "2 issues about carts")
        self.assertEqual(json.loads(await self.tool(server="tracker", tool="plain", arguments={"n": 3})), {"n": 3})
        self.assertRegex(await self.tool(server="tracker", tool="search", arguments={"query": "broken"}), "^error: ")
        self.assertRegex(await self.tool(server="tracker", tool="search"), "^error: ")
        self.assertEqual(await asyncio.gather(*[self.tool(server="tracker", tool="search", arguments={"query": q}) for q in "ab"]),
                         ["2 issues about a", "2 issues about b"])

    async def test_mistakes_and_outages_do_not_end_the_review(self):
        self.assertEqual(await self.tool(server="other"), "error: server must be one of tracker")
        self.assertEqual(await self.tool(server="tracker", tool="search", arguments="x"), "error: arguments must be an object")
        with patch.dict(os.environ, TRACKER_TOKEN="another-wrong-token"):
            self.assertRegex(await self.tool(server="tracker"), r"^error: tracker is not available \(\w+\)")
        self.assertNotIn("another-wrong-token", self.log.getvalue())
        gone = mcp.Mcp({"gone": McpServer(url="http://127.0.0.1:9/mcp", tools=["x"])})
        self.assertRegex(await gone.mcp(server="gone"), r"^error: gone is not available \(\w+\)")
        unset = mcp.Mcp({"unset": McpServer(url=self.url, key="NOBODY_SET_THIS_KEY", tools=["x"])})
        self.assertEqual(await unset.mcp(server="unset"), "error: unset is not available (KeyError). Go on without it")

    async def test_a_silent_server_is_given_up(self):
        async def silent(reader, writer):
            await reader.read()

        listener = await asyncio.start_server(silent, "127.0.0.1", 0)
        url = f"http://127.0.0.1:{listener.sockets[0].getsockname()[1]}/mcp"
        with patch.object(mcp, "SECONDS", 0.3):
            self.assertRegex(await mcp.Mcp({"slow": McpServer(url=url, tools=["x"])}).mcp(server="slow"), r"^error: slow is not available")
        listener.close()

    def test_settings_name_tools_and_never_hold_a_key(self):
        for wrong in (dict(url="http://example.com/mcp", tools=["x"]), dict(url="https://example.com/mcp", tools=[]), dict(url="https://example.com/mcp"),
                      dict(url="https://example.com/mcp", tools=["x"], key="sk-123456"), dict(url="http://localhost.example.com/mcp", tools=["x"])):
            with self.subTest(wrong), self.assertRaises(ValidationError):
                McpServer(**wrong)


if __name__ == "__main__":
    unittest.main()
