"""Request and response models of the custom endpoints routes (T78). The API key is
write-only: it is accepted in a request and never returned."""

from pydantic import BaseModel, Field

from spoolhq.services.endpoints import EndpointFields, LastTest, WireApi


class EndpointInput(EndpointFields):
    key: str | None = Field(default=None, min_length=1, max_length=10_000)
    """Stored in the OS keychain; left out keeps the stored one."""


class EndpointTest(EndpointInput):
    """The form's values, saved or not; ``key`` left out uses the stored one."""

    model: str | None = Field(
        default=None, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f]+$"
    )
    """The model the tool probe asks for; left out, the first one the endpoint lists."""


class EndpointView(BaseModel):
    name: str
    base_url: str
    wire_api: WireApi
    label: str | None
    key_set: bool
    """Whether a key is stored; never the key."""
    last_test: LastTest | None
    context_windows: dict[str, int]
    """Model -> its context window, passed to Codex for a project's run (T84)."""


class ContextWindowInput(BaseModel):
    """``PUT …/{name}/context-window``: ``context_window`` null clears it."""

    model: str = Field(min_length=1, max_length=100)
    context_window: int | None = Field(default=None, ge=1, le=10_000_000)
