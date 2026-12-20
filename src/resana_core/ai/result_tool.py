"""An optional output format for registered JSON prompts, never an executable tool."""

import json
from typing import Any

NAME = "return_result"
INSTRUCTION = (
    "Deliver the requested JSON object as the arguments of exactly one return_result call. "
    "Do not send any other content."
)


def parameters(schema: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": NAME,
                "description": "Return the requested data to the caller. No action is taken.",
                "parameters": schema,
            },
        }
    ]


def instructions(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if (
        messages
        and messages[0].get("role") == "system"
        and isinstance(messages[0].get("content"), str)
    ):
        return [
            {**messages[0], "content": messages[0]["content"] + "\n\n" + INSTRUCTION},
            *messages[1:],
        ]
    return [{"role": "system", "content": INSTRUCTION}, *messages]


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("ambiguous field")
    return value


def extract(message: dict[str, Any], finish: object) -> str | None:
    """Return a strict JSON object for the normal validator. No call leaves this boundary."""
    calls = message.get("tool_calls")
    if (
        finish not in ("stop", "tool_calls")
        or message.get("role") != "assistant"
        or message.get("function_call")
        or message.get("refusal")
        or message.get("content") not in (None, "")
        or not isinstance(calls, list)
        or len(calls) != 1
        or not isinstance(calls[0], dict)
        or calls[0].get("type") != "function"
    ):
        return None
    function = calls[0].get("function")
    if not isinstance(function, dict) or function.get("name") != NAME:
        return None
    arguments = function.get("arguments")
    if not isinstance(arguments, str):
        return None
    try:
        parsed = json.loads(arguments, object_pairs_hook=_unique)
        if not isinstance(parsed, dict):
            return None
        return (
            json.dumps(parsed, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            .encode()
            .decode()
        )
    except ValueError, RecursionError, OverflowError:
        return None
