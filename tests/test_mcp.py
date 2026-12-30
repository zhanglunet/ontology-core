"""The MCP server, asked by the official client. Skipped without the package mcp."""
import asyncio
import os
import socket
import subprocess
import sys
import time
import unittest

try:
    from mcp import Client, StdioServerParameters
except ImportError:
    Client = None

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
TRACKER = os.path.join(ROOT, "tests", "fixtures", "lookup", "tracker")
MEETING = os.path.join(ROOT, "examples", "fictional-meeting", "ontology")
ARGS = ["-m", "ontology_core", "mcp", "--ontology", TRACKER, "--ontology", MEETING]
ENV = {**os.environ, "PYTHONPATH": ROOT}


@unittest.skipIf(Client is None, "needs the package mcp")
class McpTest(unittest.TestCase):
    def ask(self, server):
        async def talk():
            async with Client(server) as client:
                tools = (await client.list_tools()).tools
                self.assertEqual({t.name for t in tools}, {"ontologies", "find", "describe", "value"})
                self.assertTrue(all(t.annotations.read_only_hint for t in tools))

                async def call(tool, **args):
                    result = await client.call_tool(tool, args)
                    self.assertFalse(result.is_error, result)
                    return result.structured_content
                self.assertEqual({o["namespace"] for o in (await call("ontologies"))["ontologies"]},
                                 {"tracker", "meeting"})
                self.assertEqual((await call("describe", concept="待办"))["concept"], "tracker:Ticket")
                self.assertEqual((await call("describe", concept="没有这个"))["status"], "none")
                self.assertEqual((await call("find", words="待办状态", limit=1))["total"], 1)
                self.assertEqual((await call("value", value="pending", concept="决策"))["status"], "found")
                self.assertEqual((await call("value", value="pending"))["status"], "ambiguous")
        asyncio.run(asyncio.wait_for(talk(), 30))

    def test_stdio(self):
        self.ask(StdioServerParameters(command=sys.executable, args=ARGS, env=ENV))

    def test_http(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        server = subprocess.Popen([sys.executable, *ARGS, "--http", "--port", str(port)], env=ENV,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                with socket.socket() as s:
                    if s.connect_ex(("127.0.0.1", port)) == 0:
                        break
                time.sleep(0.1)
            self.ask(f"http://127.0.0.1:{port}/mcp")
        finally:
            server.terminate()
            server.wait()


if __name__ == "__main__":
    unittest.main()
