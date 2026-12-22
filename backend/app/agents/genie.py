"""One chat turn: the Gemini tool loop over MCP, with consent enforced in code.

The agent never imports commerce services. Every restaurant, cart and order action is an
MCP tool call made with the user's own token.

The model never sees a confirmation id. The agent keeps it, and uses it only when the
user's very next message after the preview is an explicit yes.
"""

import copy
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from google.genai import types
from mcp import Client

from app.agents import consent, mcp_client, render
from app.agents.provider import MOCK_LABEL, ModelTurn, Provider, ProviderError
from app.agents.schema import to_gemini
from app.config import AgentSettings

logger = logging.getLogger("twiggy.genie")

CART_CHANGES = {"add_to_cart", "update_cart_item", "clear_cart"}
ORDER_TOOLS = {"place_order", "track_order", "cancel_order"}
HIDDEN = {"confirmation_id", "delivery_address"}  # never sent to the model


@dataclass
class Outcome:
    reply: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    preview: dict[str, Any] | None = None
    order: dict[str, Any] | None = None
    high_value: dict[str, Any] | None = None
    error: dict[str, str] | None = None
    new_contents: list[types.Content] = field(default_factory=list)
    pending: dict[str, Any] | None = None  # preview awaiting the user's yes


@dataclass
class _Turn:
    message: str
    previous: str
    armed: dict[str, Any] | None  # set only when this message approves the last preview
    out: Outcome = field(default_factory=Outcome)
    removed_blocked: bool = False
    notes: list[str] = field(default_factory=list)


def _declarations(tools: list[Any]) -> tuple[list[types.FunctionDeclaration], dict[str, set]]:
    declarations, arguments = [], {}
    for tool in tools:
        parameters = to_gemini(tool.input_schema)
        if tool.name == "place_order":
            parameters = {"type": "object", "properties": {}}  # the agent supplies the id
        arguments[tool.name] = set(parameters["properties"])
        declarations.append(
            types.FunctionDeclaration(
                name=tool.name,
                description=tool.description,
                parameters_json_schema=parameters,
            )
        )
    return declarations, arguments


def _refusal(turn: _Turn, name: str) -> str | None:
    """Why this call must not run now, or None."""
    if turn.armed and (name in CART_CHANGES or name == "preview_order"):
        return "APPROVED_PREVIEW_PENDING: the user approved this preview; call place_order"
    if name == "place_order" and not turn.armed:
        return (
            "CONFIRMATION_REQUIRED: preview the order, show it, and wait for the user's"
            " next message to say yes"
        )
    if name == "cancel_order" and not consent.asks_to_cancel(turn.message, turn.previous):
        return "CONFIRMATION_REQUIRED: ask the user whether to cancel this order"
    asked_before = consent.asks_to_replace(turn.previous)
    if name in CART_CHANGES and consent.asks_to_replace(turn.message) and not asked_before:
        return (
            "PERMISSION_REQUIRED: do not change the cart yet; describe the alternative with"
            " its price and ask the user to approve the replacement"
        )
    return None


def _error_code(text: str) -> str:
    # Tool errors read "... CODE: message".
    for word in text.split():
        code = word.rstrip(":")
        if word.endswith(":") and code.isupper() and len(code) > 3:
            return code
    return "INVALID_ARGUMENTS"


async def _execute(
    client: Client, turn: _Turn, call: types.FunctionCall, known: dict[str, set]
) -> dict[str, Any]:
    """Run one model-requested call and return what the model may see."""
    name, args = call.name, dict(call.args or {})
    record = {"name": name, "ok": False, "error_code": None}
    turn.out.tool_calls.append(record)

    def fail(text: str) -> dict[str, Any]:
        record["error_code"] = _error_code(text)
        return {"error": text}

    if name not in known:
        return fail(f"UNKNOWN_TOOL: there is no tool named {name}")
    if unexpected := set(args) - known[name]:
        return fail(f"INVALID_ARGUMENTS: unexpected {sorted(unexpected)}")
    if reason := _refusal(turn, name):
        return fail(reason)
    if name == "place_order":
        args = {"confirmation_id": turn.armed["confirmation_id"]}

    try:
        result = await client.call_tool(name, args)
    except Exception as error:  # noqa: BLE001 (transport failure: outcome unknown)
        logger.warning("MCP call %s failed: %s", name, type(error).__name__)
        if name == "place_order":
            turn.armed = turn.out.pending = None
            turn.notes.append(
                "I could not confirm whether the order was placed. Check your order history"
                " before trying again."
            )
        return fail("MCP_UNAVAILABLE: the commerce server did not answer")

    if result.is_error:
        text = result.content[0].text if result.content else "TOOL_FAILED: unknown error"
        response = fail(text)
        if name in CART_CHANGES | {"preview_order", "place_order", "cancel_order"}:
            detail = text.split(": ", 1)[-1] if text.startswith("Error executing") else text
            turn.notes.append(f"{name} did not succeed: {detail}")
        if name == "place_order" and record["error_code"] != "HIGH_VALUE_CONFIRMATION_REQUIRED":
            turn.armed = turn.out.pending = None
        return response

    record["ok"] = True
    data = result.structured_content or {}
    if name in CART_CHANGES:
        turn.out.pending = turn.out.preview = turn.out.high_value = None
    elif name == "preview_order":
        turn.out.preview = {k: v for k, v in data.items() if k != "confirmation_id"}
        turn.out.pending = {
            "confirmation_id": data["confirmation_id"],
            "total": data["total"],
            "high_value": data["requires_high_value_confirmation"],
        }
        turn.out.high_value = dict(turn.out.pending) if turn.out.pending["high_value"] else None
    elif name == "place_order":
        turn.out.order = data
        turn.armed = turn.out.pending = None
    visible = {k: v for k, v in data.items() if k not in HIDDEN}
    return {"untrusted_catalogue_data": visible}


def _finish(turn: _Turn, text: str, provider: Provider) -> str:
    """Add the application's own facts and drop claims that no tool result supports."""
    out = turn.out
    verified = any(c["ok"] and c["name"] in ORDER_TOOLS for c in out.tool_calls)
    if not verified and render.claims_order_placed(text):
        text = "I have not placed an order: nothing from the commerce server confirms one."
    parts = [text, *dict.fromkeys(turn.notes)]
    if out.order:
        parts.append(render.receipt(out.order))
    elif turn.armed:
        parts.append("No order has been placed yet.")
    if out.preview:
        parts.append(render.preview(out.preview))
    reply = "\n\n".join(p for p in parts if p)
    if provider.name == "test" and MOCK_LABEL not in reply:
        reply = f"{MOCK_LABEL} {reply}"
    return reply


async def run_turn(
    *,
    provider: Provider,
    settings: AgentSettings,
    token: str,
    system: str,
    history: list[types.Content],
    message: str,
    previous_message: str = "",
    pending: dict[str, Any] | None = None,
    on_model_call: Callable[[ModelTurn | None, int, str | None], None] = lambda *_: None,
) -> Outcome:
    armed = pending if pending and consent.is_explicit_yes(message) else None
    turn = _Turn(message, previous_message, copy.copy(armed))
    out = turn.out
    out.pending = armed  # any other reply drops the earlier preview
    user = types.Content(role="user", parts=[types.Part(text=message)])
    out.new_contents.append(user)
    text = ""
    try:
        async with mcp_client.session(settings.mcp_url, token, settings.timeout_seconds) as mcp:
            tools = (await mcp.list_tools()).tools
            missing = mcp_client.REQUIRED_TOOLS - {t.name for t in tools}
            if missing:
                raise RuntimeError(f"MCP server lacks tools: {sorted(missing)}")
            declarations, known = _declarations(tools)
            # Nothing below may raise through the session: it would be wrapped and lost.
            try:
                text = await _loop(
                    provider,
                    settings,
                    system,
                    history,
                    turn,
                    mcp,
                    declarations,
                    known,
                    on_model_call,
                )
            except ProviderError as error:
                out.error = {"code": error.code, "message": error.message}
    except Exception as error:  # noqa: BLE001 (the SDK raises grouped transport errors)
        logger.warning("MCP session failed: %s", type(error).__name__)
        out.error = {"code": "MCP_UNAVAILABLE", "message": "The commerce server is unavailable"}

    if out.error:
        done = ", ".join(c["name"] for c in out.tool_calls if c["ok"])
        text = f"{out.error['message']}. "
        text += f"Completed before the failure: {done}." if done else "Nothing was changed."
    out.reply = _finish(turn, text, provider)
    # History ends with a model turn holding exactly what the user was shown. Function-call
    # turns before it are kept unchanged, with their thought signatures.
    shown = types.Content(role="model", parts=[types.Part(text=out.reply)])
    last = out.new_contents[-1]
    if last.role == "model" and not any(p.function_call for p in last.parts or []):
        out.new_contents[-1] = shown
    else:
        out.new_contents.append(shown)
    return out


async def _loop(
    provider: Provider,
    settings: AgentSettings,
    system: str,
    history: list[types.Content],
    turn: _Turn,
    mcp: Client,
    declarations: list[types.FunctionDeclaration],
    known: dict[str, set],
    on_model_call: Callable[[ModelTurn | None, int, str | None], None],
) -> str:
    contents = turn.out.new_contents
    for _ in range(settings.max_model_calls):
        started = time.monotonic()
        try:
            reply = await provider.generate(system, [*history, *contents], declarations)
        except ProviderError as error:
            on_model_call(None, int((time.monotonic() - started) * 1000), error.code)
            raise
        on_model_call(reply, int((time.monotonic() - started) * 1000), None)
        contents.append(reply.content)
        if not reply.calls:
            return reply.text
        responses = []
        for call in reply.calls:
            if len(turn.out.tool_calls) >= settings.max_tool_calls:
                response = {"error": "TOOL_LIMIT: too many tool calls in one message"}
            else:
                response = await _execute(mcp, turn, call, known)
            part = types.Part.from_function_response(name=call.name, response=response)
            part.function_response.id = call.id
            responses.append(part)
        contents.append(types.Content(role="user", parts=responses))
    return "I stopped because this needed too many steps. Please narrow the request."
