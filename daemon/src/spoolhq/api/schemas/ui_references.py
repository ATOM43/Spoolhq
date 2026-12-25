"""The project's reference images. File names and notes are untrusted text."""

from typing import Literal

from pydantic import BaseModel, Field

from spoolhq.services.planner import ImageAbout, UiImages


class AddUiReference(ImageAbout):
    content: str = Field(description="The PNG or JPEG in base64, at most 5 MiB decoded.")
    replace: bool = False
    """Whether an image of that name may be replaced."""


class UiReferenceView(BaseModel):
    name: str
    """Its path in ``folder``."""
    size: int
    committed: bool
    note: str | None
    view: Literal["current", "target"] | None
    problem: str | None
    """Why this file stops the design run; null for an image it can use."""


class SkippedFile(BaseModel):
    name: str
    reason: str


class UiReferences(BaseModel):
    enabled: bool
    """``context.ui_spec``: without it no design run uses the images."""
    folder: str
    images: list[UiReferenceView]
    skipped: list[SkippedFile]
    """The files in the folder that the design run leaves out."""

    @classmethod
    def of(cls, found: UiImages, enabled: bool) -> "UiReferences":
        return cls(
            enabled=enabled,
            folder=found.folder,
            images=[
                UiReferenceView(
                    name=image.name,
                    size=image.size,
                    committed=image.committed,
                    note=image.about.note,
                    view=image.about.view,
                    problem=image.problem,
                )
                for image in found.images
            ],
            skipped=[SkippedFile(name=name, reason=reason) for name, reason in found.skipped],
        )
