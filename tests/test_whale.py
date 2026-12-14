import json
import shlex
import sys
from unittest.mock import patch

import pytest

from ichiro.whale import WhaleClient


@pytest.fixture
def fake_mcp(tmp_path):
    script = tmp_path / "fake server.py"
    script.write_text("""
import json
import sys
from pathlib import Path

with Path(sys.argv[1]).open("a") as log:
    for line in sys.stdin:
        log.write(line)
        log.flush()
        request = json.loads(line)
        assert request["jsonrpc"] == "2.0"
        if request["method"] == "notifications/initialized":
            assert "id" not in request
            continue
        if request["method"] == "initialize":
            result = {"protocolVersion": request["params"]["protocolVersion"]}
        else:
            if request["params"]["arguments"].get("disconnect"):
                break
            result = {"content": [{"type": "text", "text": "ok"}]}
        print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
""")
    log = tmp_path / "messages.jsonl"
    command = shlex.join([sys.executable, str(script), str(log)])
    with patch("ichiro.whale.os.getenv", return_value=command):
        yield log


def test_stdio_reuses_one_session_for_paper_swaps(fake_mcp):
    payload = {"mode": "paper"}
    with WhaleClient() as client:
        assert not fake_mcp.exists()
        for _ in range(2):
            assert client.call_tool("swap", payload) == {"content": [{"type": "text", "text": "ok"}]}
    requests = [json.loads(line) for line in fake_mcp.read_text().splitlines()]
    assert [r["method"] for r in requests] == [
        "initialize", "notifications/initialized", "tools/call", "tools/call",
    ]
    assert requests[2]["id"] != requests[3]["id"]
    assert requests[2]["params"] == {"name": "swap", "arguments": payload}


def test_stdio_reconnects_after_disconnect(fake_mcp):
    with WhaleClient() as client:
        with pytest.raises(RuntimeError):
            client.call_tool("swap", {"mode": "paper", "disconnect": True})
        assert client.call_tool("swap", {"mode": "paper"})["content"]
    assert fake_mcp.read_text().count('"initialize"') == 2


def test_rejects_other_tools_and_modes_before_starting_whale(fake_mcp):
    with WhaleClient() as client:
        for name, mode in [("swap", "live"), ("transfer", "paper")]:
            with pytest.raises(ValueError):
                client.call_tool(name, {"mode": mode})
    assert not fake_mcp.exists()


def test_hosted_gateway_is_refused_before_startup(fake_mcp):
    with patch("ichiro.whale.os.environ", {"WHALE_GATEWAY_URL": "hosted"}):
        with WhaleClient() as client, pytest.raises(ValueError, match="local whale"):
            client.call_tool("swap", {"mode": "paper"})
    assert not fake_mcp.exists()


def test_stdio_verification_is_read_only(fake_mcp):
    lookup = {"chainKey": "solana", "tx": "signature"}
    with WhaleClient() as client:
        client.call_tool("verify_tx", lookup)
    assert json.loads(fake_mcp.read_text().splitlines()[-1])["params"] == {
        "name": "verify_tx", "arguments": lookup,
    }
