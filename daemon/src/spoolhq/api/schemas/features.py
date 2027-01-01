"""Request and response models of the feature endpoints."""

from datetime import date

from pydantic import BaseModel

from spoolhq.services.planner import Feature, FeatureListing
from spoolhq.services.runloop import FeatureStatus
from spoolhq.services.tickets import FeatureState, brief_id


class FeatureInput(BaseModel):
    title: str
    """One line of at most 80 characters."""
    text: str
    """Markdown of at most 20,000 characters."""


class DiscardFeature(BaseModel):
    edited: list[str]
    """The edited drafts that the user agreed to lose, as ``GET`` gave them: ids, and ``UI.md``."""


class FeatureView(BaseModel):
    id: str
    title: str
    """Untrusted: a brief may come from a repository."""
    created: date
    state: FeatureState
    """``draft`` until a ticket of it is approved, then ``open``, and ``done`` at the end."""
    approved: bool
    tickets: list[str]

    @classmethod
    def of(cls, feature: Feature) -> "FeatureView":
        brief = feature.brief
        return cls(
            id=brief.id,
            title=brief.title,
            created=brief.created,
            state=feature.state,
            approved=feature.approved,
            tickets=list(feature.tickets),
        )


class InvalidFeature(BaseModel):
    id: str | None
    """Null when the file's name holds none; such a file is only the user's to fix."""
    file_name: str | None
    """Null when the file is gone and only draft tickets still name the feature."""
    errors: list[str]


class FeatureList(BaseModel):
    features: list[FeatureView]
    invalid: list[InvalidFeature]
    """The briefs that can't be read."""

    @classmethod
    def of(cls, found: FeatureListing) -> "FeatureList":
        return cls(
            features=[FeatureView.of(feature) for feature in found.features],
            invalid=[
                InvalidFeature(id=brief_id(f.file_name), file_name=f.file_name, errors=f.errors)
                for f in found.invalid
            ]
            + [InvalidFeature(id=f.id, file_name=None, errors=[f.error]) for f in found.gone],
        )


class FeatureDetailView(BaseModel):
    """One feature. It has no title, date and text when its brief can't be read or is gone."""

    id: str
    title: str | None
    """Untrusted, like ``text``."""
    created: date | None
    text: str | None
    errors: list[str]
    """What is wrong with the files that have its id."""
    state: FeatureState
    approved: bool
    tickets: list[str]
    edited: list[str]
    """The drafts that the user changed, which discarding removes too: ids, and ``UI.md``."""
    plan_blocked: str | None
    """Why it can't be planned now; null when it can. Likewise the next two."""
    edit_blocked: str | None
    discard_blocked: str | None

    @classmethod
    def of(cls, status: FeatureStatus) -> "FeatureDetailView":
        found = status.detail
        brief = found.brief
        return cls(
            id=found.id,
            title=brief.title if brief else None,
            created=brief.created if brief else None,
            text=brief.text if brief else None,
            errors=list(found.errors),
            state=found.state,
            approved=found.approved,
            tickets=list(found.tickets),
            edited=list(found.drafts.edited),
            plan_blocked=status.plan_blocked,
            edit_blocked=status.edit_blocked,
            discard_blocked=status.discard_blocked,
        )


class FeatureDiscarded(BaseModel):
    tickets: list[str]
    """The ids of the drafts that went with it."""
    edited: list[str]
    """Those of them that the user had changed, and ``UI.md`` when its changes went too."""
