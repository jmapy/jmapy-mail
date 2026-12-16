# Copyright (c) 2026 Nathan Zilora
# SPDX-License-Identifier: MIT

from typing import Self

from jmapy.models import ID
from jmapy.orm import ChangableData, DataType, GettableData, ListReference, Reference


class Thread(  # pyright: ignore[reportUnsafeMultipleInheritance]
    GettableData, ChangableData, DataType
):
    """A conversation: its emails' ids, oldest first (RFC 8621, section 3)."""

    id: Reference[Self, str] = Reference(str)
    email_ids: ListReference[Self, ID] = ListReference(ID)
