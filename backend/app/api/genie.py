from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.api.dependencies import CurrentUser, Database
from app.commerce.errors import CommerceError
from app.repositories import conversations
from app.schemas.genie import ChatRequest, ChatResponse, Conversation, ConversationList
from app.services import genie

router = APIRouter(prefix="/api/genie", tags=["genie"])
_bearer = HTTPBearer(auto_error=False)


@router.post("/chat", response_model=ChatResponse)
async def chat(
    body: ChatRequest,
    request: Request,
    user: CurrentUser,
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(_bearer)],
) -> ChatResponse:
    """The caller's own token, already verified, is what the agent uses for MCP."""
    state = request.app.state
    return await genie.chat(
        state.database, state.agent, state.provider, user.user_id, credentials.credentials, body
    )


@router.get("/conversations", response_model=ConversationList)
def list_conversations(
    user: CurrentUser,
    connection: Database,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> ConversationList:
    return ConversationList(items=conversations.recent(connection, user.user_id, limit))


@router.get("/conversations/{conversation_id}", response_model=Conversation)
def get_conversation(
    conversation_id: Annotated[int, Path(ge=1, le=2**63 - 1)],
    user: CurrentUser,
    connection: Database,
) -> Conversation:
    row = conversations.get(connection, user.user_id, conversation_id)
    if row is None:
        raise CommerceError("CONVERSATION_NOT_FOUND", "Conversation not found", 404)
    state = row.pop("messages")
    return Conversation(**row, title=state["title"], messages=state["transcript"])
