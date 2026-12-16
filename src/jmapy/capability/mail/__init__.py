# Copyright (c) 2026 Nathan Zilora
# SPDX-License-Identifier: MIT

from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from typing import ClassVar

from jmapy.capability.base import CapabilityType
from jmapy.orm import DataType
from jmapy.session import JMAPSession
from pydantic import BaseModel
from pydantic.alias_generators import to_camel

from jmapy.capability.mail.email import (
    Email,
    EmailImport,
    EmailImportResponse,
    EmailParseResponse,
    ParsedEmail,
)
from jmapy.capability.mail.mailbox import Mailbox
from jmapy.capability.mail.search_snippet import SearchSnippet
from jmapy.capability.mail.thread import Thread

__all__ = (
    "Email",
    "EmailImport",
    "EmailImportResponse",
    "EmailParseResponse",
    "MailCapability",
    "Mailbox",
    "ParsedEmail",
    "SearchSnippet",
    "Thread",
)


class MailSessionSettings(BaseModel):
    """The capability in the session's capabilities: an empty object."""


class MailAccountSettings(BaseModel):
    """The capability in an account's accountCapabilities (RFC 8621, section 1.3.1)."""

    max_mailboxes_per_email: int | None
    max_mailbox_depth: int | None
    max_size_mailbox_name: int
    max_size_attachments_per_email: int
    email_query_sort_options: list[str]
    may_create_top_level_mailbox: bool

    model_config = {"alias_generator": to_camel}  # pyright: ignore[reportUnannotatedClassAttribute]


class MailCapability[S: JMAPSession](
    CapabilityType[S, MailSessionSettings, MailAccountSettings]
):
    """
    The JMAP Mail capability (``urn:ietf:params:jmap:mail``, RFC 8621).

    Start a session with it to use `Mailbox`, `Thread`, `Email` and `SearchSnippet`.
    ``session.capability(MailCapability).account_settings(account_id)`` gives an
    account's limits, as `MailAccountSettings`.
    """

    URN: ClassVar[str] = "urn:ietf:params:jmap:mail"
    SessionInformation: ClassVar[type[BaseModel]] = MailSessionSettings
    AccountInformation: ClassVar[type[BaseModel]] = MailAccountSettings
    # Each type the session sends a request about names this capability in it.
    DATA_TYPES: Sequence[type[DataType]] = (Email, Mailbox, SearchSnippet, Thread)

    def __init__(self, session: S) -> None:  # pyright: ignore[reportMissingSuperCall]
        self.session: S = session

    @asynccontextmanager
    async def lifespan(self) -> AsyncGenerator[None]:
        yield
