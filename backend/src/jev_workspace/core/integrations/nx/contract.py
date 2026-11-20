"""Future Nx boundary. It intentionally has no transport or credentials in V1."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol


class NxFormMapper(Protocol):
    """Maps a user-confirmed recognition payload into an Nx form draft.

    Implement this only after the Nx form, authorization and data-retention contracts are supplied.
    """

    def to_form_draft(self, confirmed_fields: Mapping[str, str]) -> Mapping[str, str]: ...
