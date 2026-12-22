"""Request and response models for the Genie chat API."""

from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from app.schemas.commerce import UtcTime
from app.schemas.profile import _not_blank

ConversationId = Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]
Message = Annotated[str, Field(min_length=1, max_length=2000), AfterValidator(_not_blank)]


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: Message
    conversation_id: ConversationId | None = None  # omit to start a conversation


class ToolCall(BaseModel):
    name: str
    ok: bool
    error_code: str | None = None


class HighValue(BaseModel):
    """For the client's own approval button: POST /api/orders/confirm-high-value."""

    confirmation_id: str
    total: float


class Usage(BaseModel):
    model_calls: int
    input_tokens: int | None  # None when the provider reported nothing
    output_tokens: int | None


class ChatResponse(BaseModel):
    conversation_id: int
    reply: str
    provider: Literal["gemini", "test"]
    model: str
    mocked: bool
    tool_calls: list[ToolCall]
    preview: dict[str, Any] | None
    order: dict[str, Any] | None
    high_value_confirmation: HighValue | None
    error: dict[str, str] | None
    usage: Usage


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    text: str


class ConversationSummary(BaseModel):
    id: int
    title: str | None
    created_at: UtcTime
    updated_at: UtcTime


class ConversationList(BaseModel):
    items: list[ConversationSummary]


class Conversation(ConversationSummary):
    messages: list[ChatMessage]
