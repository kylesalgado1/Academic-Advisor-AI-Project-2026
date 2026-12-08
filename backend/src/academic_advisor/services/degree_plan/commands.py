"""Plan-change commands: what a student asks to change in the degree plan.

Each command is immutable and checked on creation. A command names only the
new setting; the service previews or applies it against the stored plan,
and every plan change (major, catalog year, or minor) goes through the same
preview and apply pipeline.

A plan has one major and zero or one minor. The minor commands name the
minor they act on explicitly, so a later plan with several minors can keep
the same commands; until then a second minor is refused
(``minor_limit_reached``).

Every command has a stable :class:`PlanCommandKind` and a canonical JSON
form (:func:`command_json`): ids only, never free text. A confirmed change
is stored in that form with the action request that authorizes it, so a
repeated confirmation can be recognized as the same change.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar, Final

from academic_advisor.domain import (
    ActionChannel,
    CatalogEditionId,
    JsonValue,
    PlanChangeOrigin,
    ProgramEditionId,
    ProposedBy,
    StudentId,
    checks,
)

MAX_ROW_ID: Final = 2**63 - 1


def row_id(value: object, *, field: str) -> int:
    """A positive database id (an ``int``, never a ``bool``)."""
    return checks.integer(value, field=field, minimum=1, maximum=MAX_ROW_ID)


def student_id(value: object) -> StudentId:
    return StudentId(row_id(value, field="student_id"))


class PlanChangeChannel(StrEnum):
    """Where a confirmed plan change comes from; it labels the change, never the rules.

    Both reach the same preview and apply pipeline. A change confirmed in
    chat (only adding, changing, or removing the minor) was proposed by the
    local assistant and is recorded with origin ``chat``, citing the
    applied action request of the student's confirmation.
    """

    #: The plan bar, the minor selector, or the settings screen.
    PLAN_SETTINGS = "plan_settings"
    #: A chat request the student confirmed in the advisor pane.
    CHAT = "chat"

    @property
    def origin(self) -> PlanChangeOrigin:
        return PlanChangeOrigin(self.value)

    @property
    def channel(self) -> ActionChannel:
        return ActionChannel(self.value)

    @property
    def proposed_by(self) -> ProposedBy:
        """Chat changes are interpreted by the assistant; the student confirms."""
        if self is PlanChangeChannel.CHAT:
            return ProposedBy.ASSISTANT
        return ProposedBy.STUDENT


class PlanCommandKind(StrEnum):
    """What a plan-change command asks for (stable codes for clients)."""

    CHANGE_MAJOR = "change_major"
    CHANGE_CATALOG_YEAR = "change_catalog_year"
    ADD_MINOR = "add_minor"
    CHANGE_MINOR = "change_minor"
    REMOVE_MINOR = "remove_minor"


@dataclass(frozen=True, slots=True, kw_only=True)
class ChangeMajor:
    """Select another major (or another catalog edition of the same major)."""

    kind: ClassVar[PlanCommandKind] = PlanCommandKind.CHANGE_MAJOR

    program_edition_id: ProgramEditionId

    def __post_init__(self) -> None:
        row_id(self.program_edition_id, field="program_edition_id")


@dataclass(frozen=True, slots=True, kw_only=True)
class ChangeCatalogYear:
    """Choose another published catalog edition (general education, graduation).

    The major keeps its own effective catalog edition; change it with
    :class:`ChangeMajor`.
    """

    kind: ClassVar[PlanCommandKind] = PlanCommandKind.CHANGE_CATALOG_YEAR

    catalog_edition_id: CatalogEditionId

    def __post_init__(self) -> None:
        row_id(self.catalog_edition_id, field="catalog_edition_id")


@dataclass(frozen=True, slots=True, kw_only=True)
class AddMinor:
    """Add a minor to a plan that has none."""

    kind: ClassVar[PlanCommandKind] = PlanCommandKind.ADD_MINOR

    program_edition_id: ProgramEditionId

    def __post_init__(self) -> None:
        row_id(self.program_edition_id, field="program_edition_id")


@dataclass(frozen=True, slots=True, kw_only=True)
class ChangeMinor:
    """Replace the selected minor (or choose another catalog edition of it).

    ``replaces`` names the minor the student saw selected; when given, the
    change is refused (``minor_selection_changed``) if another one is
    selected by now.
    """

    kind: ClassVar[PlanCommandKind] = PlanCommandKind.CHANGE_MINOR

    program_edition_id: ProgramEditionId
    replaces: ProgramEditionId | None = None

    def __post_init__(self) -> None:
        row_id(self.program_edition_id, field="program_edition_id")
        if self.replaces is not None:
            row_id(self.replaces, field="replaces")


@dataclass(frozen=True, slots=True, kw_only=True)
class RemoveMinor:
    """Remove the selected minor; coursework and history stay untouched.

    ``program_edition_id`` optionally names the minor the student saw
    selected (refused as ``minor_selection_changed`` if it is not).
    Removing when no minor is selected changes nothing.
    """

    kind: ClassVar[PlanCommandKind] = PlanCommandKind.REMOVE_MINOR

    program_edition_id: ProgramEditionId | None = None

    def __post_init__(self) -> None:
        if self.program_edition_id is not None:
            row_id(self.program_edition_id, field="program_edition_id")


type MinorChangeCommand = AddMinor | ChangeMinor | RemoveMinor
type PlanChangeCommand = (
    ChangeMajor | ChangeCatalogYear | AddMinor | ChangeMinor | RemoveMinor
)


def command_json(command: PlanChangeCommand) -> dict[str, JsonValue]:
    """The command's canonical JSON form: its kind and every id it names."""
    values: dict[str, JsonValue] = {"kind": command.kind.value}
    if isinstance(command, ChangeCatalogYear):
        values["catalog_edition_id"] = command.catalog_edition_id
    else:
        values["program_edition_id"] = command.program_edition_id
    if isinstance(command, ChangeMinor):
        values["replaces"] = command.replaces
    return values
