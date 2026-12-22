"""preview_order, place_order, track_order and cancel_order.

There is deliberately no tool for the second approval of orders above the high-value
threshold: the model must not be able to give it on the user's behalf.
"""

from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from pymysql.connections import Connection

from app.commerce.errors import CommerceError
from app.mcp_server.cart_tools import CHANGES, REMOVES
from app.mcp_server.runtime import Runtime
from app.mcp_server.schemas import McpPreview, OrderId
from app.schemas.commerce import ConfirmationId, OrderOut
from app.schemas.profile import Budget
from app.services import checkout, orders

ASK_FIRST = "Show this preview to the user and call place_order only after an explicit yes."
HIGH_VALUE_STEP = (
    "This total needs a second approval that no tool can give. The user must approve it"
    " themselves with POST /api/orders/confirm-high-value, sending confirmation_id and total,"
    " before place_order can succeed."
)


def register(server: MCPServer, runtime: Runtime) -> None:
    @server.tool(name="preview_order", annotations=CHANGES)
    async def preview_order(budget: Budget | None = None) -> McpPreview:
        """Check the cart and return the full preview with a single-use confirmation_id.

        The id expires quickly and stops working if the cart or a price changes. A new preview
        replaces the previous one.
        """
        preview = await runtime.run(
            lambda connection, user_id: checkout.preview(
                connection, runtime.pricing, user_id, budget
            )
        )
        step = HIGH_VALUE_STEP if preview.requires_high_value_confirmation else ASK_FIRST
        return McpPreview.model_validate(preview.model_dump() | {"next_step": step})

    @server.tool(name="place_order", annotations=REMOVES)
    async def place_order(confirmation_id: ConfirmationId) -> OrderOut:
        """Place the previewed order (simulated: no real food or money).

        Call only after the user has seen the preview and explicitly agreed.
        """

        def place(connection: Connection, user_id: int) -> OrderOut:
            try:
                order_id, _ = checkout.place_order(
                    connection, runtime.pricing, user_id, confirmation_id, None
                )
            except CommerceError as error:
                if error.code != "HIGH_VALUE_CONFIRMATION_REQUIRED":
                    raise
                raise CommerceError(
                    error.code, HIGH_VALUE_STEP, error.status, **error.details
                ) from None
            return orders.get(connection, user_id, order_id)

        return await runtime.run(place)

    @server.tool(name="track_order", annotations=ToolAnnotations(read_only_hint=True))
    async def track_order(order_id: OrderId | None = None) -> OrderOut:
        """Status, estimate and history of one of the signed-in user's orders.

        Without order_id, the most recent order.
        """

        def track(connection: Connection, user_id: int) -> OrderOut:
            wanted = order_id
            if wanted is None:
                latest = orders.list_page(connection, user_id, 1, 1).items
                if not latest:
                    raise CommerceError("ORDER_NOT_FOUND", "You have no orders", 404)
                wanted = latest[0].id
            return orders.get(connection, user_id, wanted)

        return await runtime.run(track)

    @server.tool(name="cancel_order", annotations=REMOVES)
    async def cancel_order(order_id: OrderId) -> OrderOut:
        """Cancel one of the signed-in user's orders. Allowed only while PLACED or ACCEPTED."""
        return await runtime.run(
            lambda connection, user_id: orders.cancel(connection, user_id, order_id)
        )
