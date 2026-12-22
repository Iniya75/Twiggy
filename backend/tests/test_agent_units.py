"""Agent pieces that need no database: schema conversion, consent, history and the real
google-genai SDK against a local stand-in for the Gemini endpoint (no live model)."""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

import pytest
from google.genai import types

from app.agents import consent, render
from app.agents.provider import GeminiProvider, ProviderError, build_provider
from app.agents.schema import UnsupportedSchema, to_gemini
from app.config import AgentSettings
from app.services.genie import trim


def test_schema_keeps_limits_as_words_and_drops_unsupported_keywords():
    budget = {
        "anyOf": [
            {
                "anyOf": [{"type": "number"}, {"type": "string"}],
                "gt": 0,
                "max_digits": 10,
                "decimal_places": 2,
            },
            {"type": "null"},
        ],
        "default": None,
        "title": "Budget",
    }
    converted = to_gemini(
        {
            "type": "object",
            "title": "x",
            "properties": {"budget": budget, "id": {"type": "string", "pattern": "^D"}},
            "required": ["id"],
        }
    )
    assert converted["properties"]["budget"] == {
        "type": "number",
        "description": "greater than 0; maximum decimal places 2",
    }
    assert converted["properties"]["id"] == {"type": "string", "description": "must match ^D"}
    assert converted["required"] == ["id"]


def test_schema_refs_are_inlined_and_unknown_shapes_rejected():
    schema = {
        "type": "object",
        "properties": {"d": {"$ref": "#/$defs/Diet"}},
        "$defs": {"Diet": {"type": "string", "enum": ["veg"]}},
    }
    assert to_gemini(schema)["properties"]["d"] == {"type": "string", "enum": ["veg"]}
    with pytest.raises(UnsupportedSchema):
        to_gemini({"anyOf": [{"type": "object"}, {"type": "array"}]})


@pytest.mark.parametrize(
    "message",
    ["yes", "Yes!", "yes, place the order", "confirm", "go ahead", "Yes please", "ஆம்"],
)
def test_explicit_yes(message):
    assert consent.is_explicit_yes(message)


@pytest.mark.parametrize(
    "message",
    ["yes?", "no", "ok", "sure", "yes but add one more", "don't place the order", "", "not yes"],
)
def test_anything_unclear_is_not_a_yes(message):
    assert not consent.is_explicit_yes(message)


def test_claimed_orders_are_detected_but_denials_are_not():
    assert render.claims_order_placed("Great, your order has been placed!")
    assert render.claims_order_placed("I\u2019ve placed it.")
    assert not render.claims_order_placed("No order placed yet.")
    assert not render.claims_order_placed("The order is not placed.")


def test_history_is_cut_only_at_user_turns():
    history = []
    for n in range(20):
        history += [
            {"role": "user", "parts": [{"text": f"m{n}"}]},
            {"role": "model", "parts": [{"function_call": {"name": "view_cart"}}]},
            {"role": "user", "parts": [{"function_response": {"response": {"big": n}}}]},
            {"role": "model", "parts": [{"text": "ok"}]},
        ]
    kept = trim(history)
    assert kept[0]["parts"][0]["text"] == "m8" and len(kept) == 48
    assert "note" in kept[2]["parts"][0]["function_response"]["response"]
    assert kept[-2]["parts"][0]["function_response"]["response"] == {"big": 19}


def test_no_key_means_no_gemini_provider_and_never_a_silent_mock():
    assert build_provider(AgentSettings()) is None
    assert build_provider(AgentSettings(provider="test")).name == "test"


class FakeGemini(BaseHTTPRequestHandler):
    status = 200
    reply: ClassVar[dict] = {}
    requests: ClassVar[list] = []

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.requests.append((self.path, json.loads(body)))
        payload = json.dumps(self.reply).encode()
        self.send_response(self.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_):
        pass


@pytest.fixture
def fake():
    handler = type("Handler", (FakeGemini,), {"requests": []})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    settings = AgentSettings(api_key="not-a-real-key", model="configured-model", timeout_seconds=5)
    base = f"http://127.0.0.1:{server.server_port}"
    yield handler, GeminiProvider(settings, base_url=base)
    server.shutdown()


DECLARATION = types.FunctionDeclaration(
    name="get_menu",
    description="Menu",
    parameters_json_schema={"type": "object", "properties": {"restaurant_id": {"type": "string"}}},
)


def test_sdk_round_trip_keeps_thought_signatures(fake):
    handler, provider = fake
    handler.reply = {
        "candidates": [
            {
                "content": {
                    "role": "model",
                    "parts": [
                        {
                            "functionCall": {"name": "get_menu", "args": {"restaurant_id": "R1"}},
                            "thoughtSignature": "c2lnbmF0dXJl",
                        }
                    ],
                }
            }
        ],
        "usageMetadata": {
            "promptTokenCount": 11,
            "candidatesTokenCount": 3,
            "thoughtsTokenCount": 2,
        },
    }
    user = types.Content(role="user", parts=[types.Part(text="hi")])
    turn = asyncio.run(provider.generate("system text", [user], [DECLARATION]))
    assert [c.name for c in turn.calls] == ["get_menu"]
    assert (turn.prompt_tokens, turn.output_tokens) == (11, 5)

    # Store as the database does, load again and send it back.
    stored = json.loads(json.dumps(turn.content.model_dump(mode="json", exclude_none=True)))
    restored = types.Content.model_validate(stored)
    assert restored.parts[0].thought_signature == b"signature"
    result = types.Part.from_function_response(name="get_menu", response={"ok": 1})
    asyncio.run(
        provider.generate(
            "s", [user, restored, types.Content(role="user", parts=[result])], [DECLARATION]
        )
    )
    path, first = handler.requests[0]
    assert "configured-model:generateContent" in path
    assert "get_menu" in json.dumps(first["tools"])
    sent = handler.requests[1][1]["contents"][1]["parts"][0]
    assert sent["thoughtSignature"].rstrip("=") == "c2lnbmF0dXJl"


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (429, "MODEL_RATE_LIMITED"),
        (403, "MODEL_REQUEST_REJECTED"),
        (503, "MODEL_UNAVAILABLE"),
    ],
)
def test_gemini_errors_are_reported_by_kind(fake, status, expected):
    handler, provider = fake
    handler.status = status
    handler.reply = {"error": {"code": status, "message": "secret detail", "status": "X"}}
    user = types.Content(role="user", parts=[types.Part(text="hi")])
    with pytest.raises(ProviderError) as caught:
        asyncio.run(provider.generate("s", [user], [DECLARATION]))
    assert caught.value.code == expected
    assert "secret detail" not in caught.value.message
