"""Model providers: Gemini through the official google-genai SDK, and a test double."""

import re
from dataclasses import dataclass
from typing import Any, Protocol

from google import genai
from google.genai import errors, types

from app.agents.consent import is_explicit_yes
from app.config import AgentSettings


class ProviderError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class ModelTurn:
    content: types.Content  # appended to history unchanged, keeping thought signatures
    prompt_tokens: int | None = None
    output_tokens: int | None = None

    @property
    def calls(self) -> list[types.FunctionCall]:
        return [p.function_call for p in self.content.parts or [] if p.function_call]

    @property
    def text(self) -> str:
        parts = self.content.parts or []
        return "".join(p.text for p in parts if p.text and not p.thought).strip()


class Provider(Protocol):
    name: str
    model: str

    async def generate(
        self,
        system: str,
        contents: list[types.Content],
        declarations: list[types.FunctionDeclaration],
    ) -> ModelTurn: ...


class GeminiProvider:
    name = "gemini"

    def __init__(self, settings: AgentSettings, *, base_url: str | None = None) -> None:
        self.model = settings.model
        options = types.HttpOptions(timeout=settings.timeout_seconds * 1000, base_url=base_url)
        self._client = genai.Client(
            api_key=settings.api_key.get_secret_value(), http_options=options
        )

    async def generate(
        self,
        system: str,
        contents: list[types.Content],
        declarations: list[types.FunctionDeclaration],
    ) -> ModelTurn:
        config = types.GenerateContentConfig(
            system_instruction=system,
            tools=[types.Tool(function_declarations=declarations)],
            # The agent runs every call itself, so that its consent checks apply.
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        try:
            response = await self._client.aio.models.generate_content(
                model=self.model, contents=contents, config=config
            )
        except errors.APIError as error:
            raise _api_error(error.code) from None
        except Exception as error:  # noqa: BLE001 (network errors vary by HTTP library)
            raise ProviderError(
                "MODEL_UNAVAILABLE", f"Gemini could not be reached ({type(error).__name__})"
            ) from None

        candidate = response.candidates[0] if response.candidates else None
        content = candidate.content if candidate else None
        if not content or not content.parts:
            raise ProviderError("MODEL_EMPTY_RESPONSE", "Gemini returned no usable answer")
        usage = response.usage_metadata
        output = None
        if usage and usage.candidates_token_count is not None:
            output = usage.candidates_token_count + (usage.thoughts_token_count or 0)
        return ModelTurn(content, usage.prompt_token_count if usage else None, output)


def _api_error(status: int) -> ProviderError:
    if status == 429:
        return ProviderError("MODEL_RATE_LIMITED", "Gemini's rate limit or quota was reached")
    if status in (400, 401, 403, 404):
        return ProviderError(
            "MODEL_REQUEST_REJECTED",
            f"Gemini rejected the request (HTTP {status}); check GEMINI_API_KEY and GEMINI_MODEL",
        )
    return ProviderError("MODEL_UNAVAILABLE", f"Gemini is unavailable (HTTP {status})")


MOCK_LABEL = "[TEST PROVIDER: mocked reply, not from Gemini]"


class TestProvider:
    """Keyword rules standing in for the model, for tests and local development only."""

    __test__ = False  # not a pytest class
    name = "test"
    model = "test-provider"

    async def generate(
        self,
        system: str,
        contents: list[types.Content],
        declarations: list[types.FunctionDeclaration],
    ) -> ModelTurn:
        last = contents[-1].parts
        if results := [p.function_response for p in last if p.function_response]:
            summary = ", ".join(
                f"{r.name} {'failed' if 'error' in r.response else 'succeeded'}" for r in results
            )
            return _say(f"Tools run: {summary}.")
        message = last[0].text or ""
        if call := _rule(message):
            part = types.Part(function_call=types.FunctionCall(name=call[0], args=call[1]))
            return ModelTurn(types.Content(role="model", parts=[part]))
        return _say("Try: find veg food under 300, menu R001, add D0001, show cart, preview.")


def _say(text: str) -> ModelTurn:
    part = types.Part(text=f"{MOCK_LABEL} {text}")
    return ModelTurn(types.Content(role="model", parts=[part]))


def _rule(message: str) -> tuple[str, dict[str, Any]] | None:
    text = message.lower()
    dish = re.search(r"\bd\d{4}\b", text)
    number = re.search(r"\b(?:to|x)\s*(\d{1,2})\b", text)
    if is_explicit_yes(message):
        return "place_order", {}
    if dish and re.search(r"\b(set|change|make|remove)\b", text):
        quantity = 0 if "remove" in text else int(number[1]) if number else 1
        return "update_cart_item", {"dish_id": dish[0].upper(), "quantity": quantity}
    if dish and "add" in text:
        quantity = int(number[1]) if number else 1
        return "add_to_cart", {"dish_id": dish[0].upper(), "quantity": quantity}
    if restaurant := re.search(r"\br\d{3}\b", text):
        return "get_menu", {"restaurant_id": restaurant[0].upper()}
    if "clear" in text:
        return "clear_cart", {}
    if "cart" in text:
        return "view_cart", {}
    if "preview" in text or "checkout" in text:
        return "preview_order", {}
    if "cancel" in text and (order := re.search(r"\d+", text)):
        return "cancel_order", {"order_id": int(order[0])}
    if "track" in text:
        return "track_order", {}
    if "find" in text or "search" in text:
        args: dict[str, Any] = {}
        if price := re.search(r"under\D{0,3}(\d+)", text):
            args["max_price"] = int(price[1])
        if "spicy" in text:
            args["spice_min"] = 3
        if re.search(r"\bveg", text):
            args["vegetarian"] = True
        return "search_restaurants", args
    return None


def build_provider(settings: AgentSettings) -> Provider | None:
    if settings.provider == "test":
        return TestProvider()
    return GeminiProvider(settings) if settings.api_key else None
