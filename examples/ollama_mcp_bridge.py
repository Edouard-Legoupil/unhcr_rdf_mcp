#!/usr/bin/env python3
"""
Ollama <-> UNHCR MCP bridge.

Ollama has no native MCP support (as of 0.15.x), so this script connects the
two: it launches the UNHCR MCP server over stdio, exposes its tools to a local
Ollama model through /api/chat, executes the calls the model asks for, and
feeds the results back until the model produces a final answer.

Usage:
    python examples/ollama_mcp_bridge.py "How many refugees were in Kenya in 2024?"
    python examples/ollama_mcp_bridge.py --model qwen2.5-coder:7b "List the datasets"
    python examples/ollama_mcp_bridge.py --show-tools

Requires: `ollama serve` running, an installed model, and this package's
dependencies (the `mcp` SDK ships with fastmcp).

Note on models: small models are sloppy tool callers. This script tolerates the
common failure modes (a tool call emitted as JSON in `content` instead of
`tool_calls`, and unknown/extra arguments) and feeds schema errors back to the
model instead of crashing.
"""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

REPO_ROOT = Path(__file__).resolve().parent.parent
SERVER_SCRIPT = REPO_ROOT / "mcp_server.py"
DEFAULT_OLLAMA = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
MAX_TURNS = 6


def to_ollama_tools(mcp_tools) -> List[Dict[str, Any]]:
    """Convert MCP tool definitions into Ollama's tools format."""
    tools = []
    for tool in mcp_tools:
        schema = tool.inputSchema or {"type": "object", "properties": {}}
        # Ollama only needs the object schema itself.
        schema.pop("title", None)
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": (tool.description or "")[:1024],
                    "parameters": schema,
                },
            }
        )
    return tools


def clean_arguments(raw: Any, schema: Dict[str, Any]) -> Dict[str, Any]:
    """Keep only arguments the tool's schema declares.

    Small models routinely add invented keys or nest values one level too deep.
    Anything unrecognised is dropped rather than sent upstream, where it would
    become a confusing 400.
    """
    if not isinstance(raw, dict):
        return {}

    props = (schema or {}).get("properties") or {}
    cleaned: Dict[str, Any] = {}

    for key, value in raw.items():
        if key not in props:
            # Try to recover a nested {"key": {...}} shape.
            if isinstance(value, dict) and len(value) == 1:
                inner_key, inner_value = next(iter(value.items()))
                if inner_key in props:
                    cleaned[inner_key] = inner_value
            continue

        expected = (props.get(key) or {}).get("type")
        if expected == "string":
            if isinstance(value, dict) and len(value) == 1:
                # Observed shape: {"object": "Kenya"} for a plain string.
                inner = next(iter(value.values()))
                if isinstance(inner, str):
                    value = inner
                else:
                    value = json.dumps(value)
            elif isinstance(value, (dict, list)):
                value = json.dumps(value)
        elif expected == "integer" and isinstance(value, str):
            try:
                value = int(value)
            except ValueError:
                continue
        cleaned[key] = value

    return cleaned


def parse_content_tool_call(content: str) -> Optional[Dict[str, Any]]:
    """Recover a tool call emitted as JSON text in `content`.

    Some models (qwen2.5-coder among them) answer with
    ``{"name": ..., "arguments": {...}}`` instead of a real tool_calls entry.
    """
    if not content:
        return None
    text = content.strip()
    if not text.startswith("{"):
        return None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None

    name = parsed.get("name") or parsed.get("tool") or parsed.get("function")
    args = parsed.get("arguments") or parsed.get("parameters") or {}
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            args = {}
    if isinstance(name, str) and isinstance(args, dict):
        return {"name": name, "arguments": args}
    return None


def extract_text(result) -> str:
    """Flatten an MCP tool result into text for the model."""
    chunks = []
    for item in result.content or []:
        text = getattr(item, "text", None)
        if text is not None:
            chunks.append(text)
    if chunks:
        return "\n".join(chunks)
    structured = getattr(result, "structuredContent", None)
    return json.dumps(structured) if structured is not None else ""


async def ask_ollama(
    http: httpx.AsyncClient,
    base_url: str,
    model: str,
    messages: List[Dict[str, Any]],
    tools: List[Dict[str, Any]],
) -> Dict[str, Any]:
    response = await http.post(
        f"{base_url}/api/chat",
        json={
            "model": model,
            "messages": messages,
            "tools": tools,
            "stream": False,
            "options": {"temperature": 0},
        },
        timeout=httpx.Timeout(600.0, connect=10.0),
    )
    response.raise_for_status()
    return response.json()


async def run(args) -> int:
    server_params = StdioServerParameters(
        command=sys.executable,
        args=[str(SERVER_SCRIPT)],
        cwd=str(REPO_ROOT),
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            listed = await session.list_tools()
            tools = to_ollama_tools(listed.tools)
            schemas = {tool.name: tool.inputSchema or {} for tool in listed.tools}

            if args.show_tools:
                for tool in listed.tools:
                    first_line = (tool.description or "").strip().splitlines()
                    print(f"{tool.name}: {first_line[0] if first_line else ''}")
                return 0

            print(f"Connected. {len(tools)} MCP tools available; model={args.model}\n")

            messages: List[Dict[str, Any]] = [
                {
                    "role": "system",
                    "content": (
                        "You answer questions about UNHCR refugee data using the "
                        "provided tools. Call tools to get real numbers; never "
                        "invent data. Keep final answers short and cite the "
                        "indicator code and time period you used."
                    ),
                },
                {"role": "user", "content": args.question},
            ]

            async with httpx.AsyncClient() as http:
                for turn in range(1, MAX_TURNS + 1):
                    payload = await ask_ollama(
                        http, args.ollama, args.model, messages, tools
                    )
                    message = payload.get("message") or {}
                    content = message.get("content") or ""
                    tool_calls = message.get("tool_calls") or []

                    calls: List[Dict[str, Any]] = []
                    for call in tool_calls:
                        fn = call.get("function") or {}
                        calls.append(
                            {
                                "name": fn.get("name", ""),
                                "arguments": fn.get("arguments") or {},
                            }
                        )
                    if not calls and not content.strip():
                        print("Model returned neither content nor a tool call.")
                        return 1
                    if not calls:
                        recovered = parse_content_tool_call(content)
                        if recovered:
                            print(f"[turn {turn}] recovered tool call from content")
                            calls = [recovered]
                        else:
                            print(content.strip())
                            return 0

                    messages.append(
                        {"role": "assistant", "content": content, "tool_calls": tool_calls}
                    )

                    for call in calls:
                        name = call["name"]
                        if name not in schemas:
                            print(f"[turn {turn}] unknown tool {name!r}; skipping")
                            continue
                        arguments = clean_arguments(call["arguments"], schemas[name])
                        print(f"[turn {turn}] -> {name}({json.dumps(arguments)})")

                        result = await session.call_tool(name, arguments)
                        text = extract_text(result)
                        if getattr(result, "isError", False):
                            text = f"ERROR: {text}"
                        print(f"           {text[:300].replace(chr(10), ' ')}"
                              f"{'...' if len(text) > 300 else ''}")

                        messages.append(
                            {
                                "role": "tool",
                                "tool_name": name,
                                "content": text[:12000],
                            }
                        )

        print("\n(no final answer within turn limit)")
        return 1


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Ask a local Ollama model questions, answered via the UNHCR MCP server."
    )
    parser.add_argument("question", nargs="?", help="Question to ask")
    parser.add_argument("--model", default="llama3.2:1b", help="Ollama model name")
    parser.add_argument("--ollama", default=DEFAULT_OLLAMA, help="Ollama base URL")
    parser.add_argument(
        "--show-tools", action="store_true", help="List the MCP tools and exit"
    )
    args = parser.parse_args()

    if not args.question and not args.show_tools:
        parser.error("a question is required (or pass --show-tools)")

    sys.exit(asyncio.run(run(args)))


if __name__ == "__main__":
    main()
