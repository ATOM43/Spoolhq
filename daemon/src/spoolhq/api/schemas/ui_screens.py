"""The screens a ticket may name. Ids and routes are untrusted text."""

from typing import Literal

from pydantic import BaseModel

from spoolhq.services.scheduler import UiScreens


class UiScreenView(BaseModel):
    id: str
    route: str | None
    """Null for a dialog or a desktop view."""
    status: Literal["existing", "changed", "new"]


class NoUiScreens(BaseModel):
    code: Literal["off", "none", "unreadable"]
    message: str


class UiScreensView(BaseModel):
    screens: list[UiScreenView]
    reason: NoUiScreens | None
    """Why there is no spec to name screens of; null with one, even without screens."""

    @classmethod
    def of(cls, found: UiScreens) -> "UiScreensView":
        return cls(
            screens=[UiScreenView(id=s.id, route=s.route, status=s.status) for s in found.screens],
            reason=NoUiScreens(code=found.code, message=found.reason or "") if found.code else None,
        )
