from typing import Literal, NotRequired

from langgraph.graph import MessagesState

Route = Literal["shopping", "orders", "policy", "general"]


class ShopState(MessagesState):
    user_id: str
    route: NotRequired[Route]
    # Set by a tool when the customer asks for something irreversible. The graph pauses at the
    # approval node; the model never executes these actions itself.
    pending_action: NotRequired[dict | None]
    tool_rounds: NotRequired[int]
    blocked: NotRequired[bool]
