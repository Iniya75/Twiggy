"""Load a conversation, run one agent turn, and save the result and model usage.

This service touches only conversation, profile and usage rows. Ordering happens solely
through MCP, inside the agent.
"""

import asyncio
from typing import Any

from google.genai import types
from pymysql.connections import Connection

from app.agents.genie import run_turn
from app.agents.prompt import system_instruction
from app.agents.provider import ModelTurn, Provider
from app.commerce.errors import CommerceError
from app.config import AgentSettings, DatabaseSettings
from app.database.connection import open_connection
from app.repositories import carts, conversations
from app.schemas.genie import ChatRequest, ChatResponse, Usage

KEPT_TURNS = 12  # turns sent to the model
FULL_RESULT_TURNS = 3  # older tool results are shortened to save tokens
KEPT_MESSAGES = 200


def _is_user_text(content: dict[str, Any]) -> bool:
    return content["role"] == "user" and "text" in content["parts"][0]


def trim(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Cut only at the start of a user turn, so calls and their results stay paired."""
    starts = [i for i, c in enumerate(history) if _is_user_text(c)]
    if len(starts) > KEPT_TURNS:
        cut = starts[-KEPT_TURNS]
        history = history[cut:]
        starts = [s - cut for s in starts[-KEPT_TURNS:]]
    old = starts[-FULL_RESULT_TURNS] if len(starts) > FULL_RESULT_TURNS else 0
    for content in history[:old]:
        for part in content["parts"]:
            if response := part.get("function_response"):
                response["response"] = {"note": "older result removed; call the tool again"}
    return history


def _new_state(title: str) -> dict[str, Any]:
    return {"title": title[:80], "history": [], "transcript": [], "pending": None}


def _open(
    database: DatabaseSettings, connection: Connection, user_id: int, request: ChatRequest
) -> tuple[int, dict[str, Any], dict[str, Any]]:
    """Lock and load the conversation. The lock lasts as long as this connection."""
    conversation_id = request.conversation_id
    if conversation_id is None:
        conversation_id = conversations.create(connection, user_id, _new_state(request.message))
        connection.commit()
    if not conversations.try_lock(connection, conversation_id):
        raise CommerceError("CONVERSATION_BUSY", "A reply is still being written; try again", 409)
    row = conversations.get(connection, user_id, conversation_id)
    if row is None:
        raise CommerceError("CONVERSATION_NOT_FOUND", "Conversation not found", 404)
    profile = carts.checkout_profile(connection, user_id, lock=False) or {}
    connection.commit()
    return conversation_id, row["messages"], profile


async def chat(
    database: DatabaseSettings,
    settings: AgentSettings,
    provider: Provider | None,
    user_id: int,
    token: str,
    request: ChatRequest,
) -> ChatResponse:
    if provider is None:
        raise CommerceError(
            "AGENT_NOT_CONFIGURED", "Set GEMINI_API_KEY in .env to use the Genie agent", 503
        )
    with open_connection(database) as connection:
        conversation_id, state, profile = await asyncio.to_thread(
            _open, database, connection, user_id, request
        )
        calls: list[tuple[ModelTurn | None, int, str | None]] = []
        users = [m["text"] for m in state["transcript"] if m["role"] == "user"]
        outcome = await run_turn(
            provider=provider,
            settings=settings,
            token=token,
            system=system_instruction(profile),
            history=[types.Content.model_validate(c) for c in state["history"]],
            message=request.message,
            previous_message=users[-1] if users else "",
            pending=state["pending"],
            on_model_call=lambda *call: calls.append(call),
        )
        added = [c.model_dump(mode="json", exclude_none=True) for c in outcome.new_contents]
        state["history"] = trim(state["history"] + added)
        state["transcript"] = (
            state["transcript"]
            + [
                {"role": "user", "text": request.message},
                {"role": "assistant", "text": outcome.reply},
            ]
        )[-KEPT_MESSAGES:]
        state["pending"] = outcome.pending

        def save() -> None:
            conversations.save(connection, user_id, conversation_id, state)
            for reply, latency, error in calls:
                conversations.log_usage(
                    connection,
                    user_id,
                    conversation_id,
                    provider.model,
                    reply.prompt_tokens if reply else None,
                    reply.output_tokens if reply else None,
                    latency,
                    error,
                )
            connection.commit()

        await asyncio.to_thread(save)

    def total(name: str) -> int | None:
        known = [getattr(r, name) for r, _, _ in calls if r and getattr(r, name) is not None]
        return sum(known) if known else None

    return ChatResponse(
        conversation_id=conversation_id,
        reply=outcome.reply,
        provider=provider.name,
        model=provider.model,
        mocked=provider.name == "test",
        tool_calls=outcome.tool_calls,
        preview=outcome.preview,
        order=outcome.order,
        high_value_confirmation=outcome.high_value,
        error=outcome.error,
        usage=Usage(
            model_calls=len(calls),
            input_tokens=total("prompt_tokens"),
            output_tokens=total("output_tokens"),
        ),
    )
