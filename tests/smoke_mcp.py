"""Smoke test for CareerRadar FastMCP stdio handshake and tool listing."""

from __future__ import annotations

import json
import subprocess
import sys


def main() -> None:
    proc = subprocess.Popen(
        [sys.executable, "-m", "careerradar.mcp.server"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    try:
        assert proc.stdin and proc.stdout
        proc.stdin.write(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "smoke-test", "version": "1.0"},
                    },
                }
            )
            + "\n"
        )
        proc.stdin.flush()
        init = json.loads(proc.stdout.readline())
        assert "result" in init, f"Initialize failed: {init}"

        # MCP requires notifications/initialized before tools/list in strict servers.
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}) + "\n")
        proc.stdin.flush()
        listing = json.loads(proc.stdout.readline())
        tools = sorted(t["name"] for t in listing["result"]["tools"])
        expected = sorted(
            [
                "search_jobs",
                "get_job_details",
                "filter_saved_jobs",
                "list_job_sources",
                "extract_public_contacts",
                "get_user_profile",
                "update_user_profile",
                "upsert_user_skill",
                "evaluate_job_match",
                "match_saved_jobs",
                "analyze_market_skills",
            ]
        )
        assert tools == expected, f"Expected {expected}, got {tools}"

        proc.stdin.write(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "list_job_sources", "arguments": {}},
                }
            )
            + "\n"
        )
        proc.stdin.flush()
        call_res = json.loads(proc.stdout.readline())
        assert not call_res["result"].get("isError"), f"list_job_sources failed: {call_res}"

        print("MCP STDIO HANDSHAKE PASSED:", tools)
        print("SOURCES:", call_res["result"]["content"][0]["text"])
    finally:
        proc.terminate()
        proc.wait(timeout=5)


if __name__ == "__main__":
    main()
