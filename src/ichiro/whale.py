from contextlib import AbstractContextManager
import json
import os
from select import select
import shlex
import subprocess


class WhaleClient(AbstractContextManager):
    def __init__(self):
        self._process = None
        self._request_id = 0

    def __exit__(self, *exc):
        self.close()

    def close(self):
        process, self._process = self._process, None
        if process is not None:
            with process:
                process.stdin.close()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()

    def _send(self, message):
        self._process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
        self._process.stdin.flush()

    def _request(self, method, params):
        self._request_id += 1
        self._send({"id": self._request_id, "method": method, "params": params})
        stdout = self._process.stdout
        if not select([stdout], [], [], 30)[0]:
            raise TimeoutError("whale MCP response timed out")
        line = stdout.readline()
        if not line:
            raise RuntimeError("whale MCP closed stdout")
        reply = json.loads(line)
        if (not isinstance(reply, dict) or reply.get("jsonrpc") != "2.0"
                or reply.get("id") != self._request_id or "error" in reply
                or not isinstance(reply.get("result"), dict)):
            raise RuntimeError(f"invalid whale MCP response to {method}")
        return reply["result"]

    def _connect(self):
        if os.environ.get("WHALE_GATEWAY_URL"):
            raise ValueError("forward paper requires local whale tools")
        command = shlex.split(os.getenv("WHALE_MCP_COMMAND", "node dist/src/mcp-server.js"))
        if not command:
            raise ValueError("WHALE_MCP_COMMAND is empty")
        self._process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, encoding="utf-8", bufsize=1,
        )
        result = self._request("initialize", {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "ichiro", "version": "0.1.0"},
        })
        if result.get("protocolVersion") != "2025-03-26":
            raise RuntimeError("unsupported whale MCP protocol version")
        self._send({"method": "notifications/initialized"})

    def call_tool(self, name, payload):
        if name != "verify_tx" and (name != "swap" or payload.get("mode") != "paper"):
            raise ValueError("whale client only supports paper swaps")
        try:
            if self._process is None:
                self._connect()
            return self._request("tools/call", {"name": name, "arguments": payload})
        except Exception:
            self.close()
            raise
