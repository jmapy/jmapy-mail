# Copyright (c) 2026 Nathan Zilora
# SPDX-License-Identifier: MIT

import datetime as dt
from collections.abc import Iterable, Mapping
from typing import (
    TYPE_CHECKING,
    Any,
    Literal,
    NamedTuple,
    Self,
    TypeAliasType,
    final,
    overload,
    override,
)

from jmapy.models import ID
from jmapy.orm import (
    ChangableData,
    CopyableData,
    DataType,
    DictReference,
    GetResponse,
    GettableData,
    ListReference,
    NullListReference,
    NullReference,
    QueryableData,
    QueryChangableData,
    QueryChangesResponse,
    QueryResponse,
    Reference,
    SetError,
    SettableData,
)
from jmapy.orm.base import (
    DEFAULT,
    DEFAULT_ACCOUNT,
    DataTypeMeta,
    MethodCall,
    MethodChain,
    NullDictReference,
    ReferenceBase,
    _DataType,  # pyright: ignore[reportPrivateUsage]
    _read,  # pyright: ignore[reportPrivateUsage]
    bind_arg,
    utc_date,
)
from jmapy.orm.filtering import Comparator, FilterCondition, FilterOperator
from pydantic import TypeAdapter


@final
class Keywords:
    """
    The registered keywords (RFC 8621, section 4.1.1), for `Email.keywords`.

    Such as ``Email.has_keyword(Keywords.SEEN)``, or ``Email.keywords[Keywords.SEEN]``
    in a patch.
    """

    DRAFT = "$draft"
    SEEN = "$seen"
    FLAGGED = "$flagged"
    ANSWERED = "$answered"
    FORWARDED = "$forwarded"
    PHISHING = "$phishing"
    JUNK = "$junk"
    NOT_JUNK = "$notjunk"


@final
class Header:
    """
    Header field names, for `Email.header` and `Email.header_contains`.

    The type aliases group them by the forms RFC 8621 lets them be read as (section
    4.1.2): ``TEXT_HEADERS`` as `Text`, ``ADDRESS_HEADERS`` as `Addresses` or
    `GroupedAddresses`, ``MESSAGE_ID_HEADERS`` as `MessageIds`, ``DATE_HEADERS`` as
    `Date` and ``URL_HEADERS`` as `URLs`. Any header can be read raw, or as `Text`.
    """

    SUBJECT = "Subject"
    COMMENTS = "Comments"
    KEYWORDS = "Keywords"
    LIST_ID = "List-Id"

    type TEXT_HEADERS = Literal["Subject", "Comments", "Keywords", "List-Id"]

    FROM = "From"
    SENDER = "Sender"
    REPLY_TO = "Reply-To"
    TO = "To"
    CC = "Cc"
    BCC = "Bcc"
    RESENT_FROM = "Resent-From"
    RESENT_SENDER = "Resent-Sender"
    RESENT_REPLY_TO = "Resent-Reply-To"
    RESENT_TO = "Resent-To"
    RESENT_CC = "Resent-Cc"
    RESENT_BCC = "Resent-Bcc"

    type ADDRESS_HEADERS = Literal[
        "From",
        "Sender",
        "Reply-To",
        "To",
        "Cc",
        "Bcc",
        "Resent-From",
        "Resent-Sender",
        "Resent-Reply-To",
        "Resent-To",
        "Resent-Cc",
        "Resent-Bcc",
    ]

    MESSAGE_ID = "Message-ID"
    IN_REPLY_TO = "In-Reply-To"
    REFERENCES = "References"
    RESENT_MESSAGE_ID = "Resent-Message-Id"

    type MESSAGE_ID_HEADERS = Literal[
        "Message-ID", "In-Reply-To", "References", "Resent-Message-Id"
    ]

    DATE = "Date"
    RESENT_DATE = "Resent-Date"

    type DATE_HEADERS = Literal["Date", "Resent-Date"]

    LIST_HELP = "List-Help"
    LIST_UNSUBSCRIBE = "List-Unsubscribe"
    LIST_SUBSCRIBE = "List-Subscribe"
    LIST_POST = "List-Post"
    LIST_OWNER = "List-Owner"
    LIST_ARCHIVE = "List-Archive"

    type URL_HEADERS = Literal[
        "List-Help",
        "List-Unsubscribe",
        "List-Subscribe",
        "List-Post",
        "List-Owner",
        "List-Archive",
    ]


class EmailAddress(DataType):
    """A mailbox of an address header (RFC 8621, section 4.1.2.3)."""

    name: NullReference[Self, str] = NullReference(str)
    email: Reference[Self, str] = Reference(str)


class EmailAddressGroup(DataType):
    """A group of an address header, or its addresses outside one (4.1.2.4)."""

    name: NullReference[Self, str] = NullReference(str)
    addresses: ListReference[Self, EmailAddress] = ListReference(EmailAddress)


class HeaderType[T, O: bool, L: bool](NamedTuple):
    """
    A form a header can be fetched in (RFC 8621, section 4.1.2).

    Its value is a py_type, or a list of them if listed; nullable if the value
    is null when the header doesn't parse as the form.
    """

    srv_type: str
    py_type: type[T]
    nullable: O
    listed: L


class EmailHeader(DataType):
    """A header field of the message, its value raw (RFC 8621, section 4.1.3)."""

    name: Reference[Self, str] = Reference(str)
    value: Reference[Self, str] = Reference(str)


#: The value decoded and unfolded, without leading spaces (``asText``).
Text = HeaderType[str, False, False]("Text", str, nullable=False, listed=False)
#: The addresses, groups flattened (``asAddresses``).
Addresses = HeaderType[EmailAddress, False, True](
    "Addresses", EmailAddress, nullable=False, listed=True
)
#: The addresses, in their groups (``asGroupedAddresses``).
GroupedAddresses = HeaderType[EmailAddressGroup, False, True](
    "GroupedAddresses", EmailAddressGroup, nullable=False, listed=True
)
#: The message ids, without angle brackets; None if it doesn't parse
#: (``asMessageIds``).
MessageIds = HeaderType[str, True, True]("MessageIds", str, nullable=True, listed=True)
#: A timezone-aware datetime; None if it doesn't parse (``asDate``).
Date = HeaderType[dt.datetime, True, False](
    "Date", dt.datetime, nullable=True, listed=False
)
#: The URLs, without angle brackets; None if it doesn't parse (``asURLs``).
URLs = HeaderType[str, True, True]("URLs", str, nullable=True, listed=True)


class _HeaderMixin:
    if TYPE_CHECKING:

        @overload
        def header(  # pyright: ignore[reportInconsistentOverload]
            self: Self,
            /,
            *,
            header: str,
            as_type: None = None,
            all: Literal[False] = False,
        ) -> str | None: ...
        @overload
        def header(
            self: Self, /, *, header: str, as_type: None = None, all: Literal[True]
        ) -> list[str]: ...
        @overload
        @classmethod
        def header(
            cls: type[Self],
            /,
            *,
            header: str,
            as_type: None = None,
            all: Literal[False] = False,
        ) -> NullReference[Self, str]: ...
        @overload
        @classmethod
        def header(
            cls: type[Self],
            /,
            *,
            header: str,
            as_type: None = None,
            all: Literal[True],
        ) -> ListReference[Self, str]: ...

        @overload
        def header[T](
            self: Self,
            /,
            *,
            header: str,
            as_type: HeaderType[T, Literal[False], Literal[False]],
            all: Literal[False] = False,
        ) -> T | None: ...
        @overload
        def header[T](
            self: Self,
            /,
            *,
            header: str,
            as_type: HeaderType[T, Literal[False], Literal[True]],
            all: Literal[False] = False,
        ) -> list[T] | None: ...
        @overload
        def header[T](
            self: Self,
            /,
            *,
            header: str,
            as_type: HeaderType[T, Literal[True], Literal[False]],
            all: Literal[False] = False,
        ) -> T | None: ...
        @overload
        def header[T](
            self: Self,
            /,
            *,
            header: str,
            as_type: HeaderType[T, Literal[True], Literal[True]],
            all: Literal[False] = False,
        ) -> list[T] | None: ...
        @overload
        def header[T](
            self: Self,
            /,
            *,
            header: str,
            as_type: HeaderType[T, Literal[False], Literal[False]],
            all: Literal[True],
        ) -> list[T]: ...
        @overload
        def header[T](
            self: Self,
            /,
            *,
            header: str,
            as_type: HeaderType[T, Literal[False], Literal[True]],
            all: Literal[True],
        ) -> list[list[T]]: ...
        @overload
        def header[T](
            self: Self,
            /,
            *,
            header: str,
            as_type: HeaderType[T, Literal[True], Literal[False]],
            all: Literal[True],
        ) -> list[T | None]: ...
        @overload
        def header[T](
            self: Self,
            /,
            *,
            header: str,
            as_type: HeaderType[T, Literal[True], Literal[True]],
            all: Literal[True],
        ) -> list[list[T] | None]: ...

        @overload
        @classmethod
        def header[T](
            cls: type[Self],
            /,
            *,
            header: str,
            as_type: HeaderType[T, Literal[False], Literal[False]],
            all: Literal[False] = False,
        ) -> NullReference[Self, T]: ...
        @overload
        @classmethod
        def header[T](
            cls: type[Self],
            /,
            *,
            header: str,
            as_type: HeaderType[T, Literal[False], Literal[True]],
            all: Literal[False] = False,
        ) -> NullListReference[Self, T]: ...
        @overload
        @classmethod
        def header[T](
            cls: type[Self],
            /,
            *,
            header: str,
            as_type: HeaderType[T, Literal[True], Literal[False]],
            all: Literal[False] = False,
        ) -> NullReference[Self, T]: ...
        @overload
        @classmethod
        def header[T](
            cls: type[Self],
            /,
            *,
            header: str,
            as_type: HeaderType[T, Literal[True], Literal[True]],
            all: Literal[False] = False,
        ) -> NullListReference[Self, T]: ...
        @overload
        @classmethod
        def header[T](
            cls: type[Self],
            /,
            *,
            header: str,
            as_type: HeaderType[T, Literal[False], Literal[False]],
            all: Literal[True],
        ) -> ListReference[Self, T]: ...
        @overload
        @classmethod
        def header[T](
            cls: type[Self],
            /,
            *,
            header: str,
            as_type: HeaderType[T, Literal[False], Literal[True]],
            all: Literal[True],
        ) -> ListReference[Self, ListReference[Self, T]]: ...
        @overload
        @classmethod
        def header[T](
            cls: type[Self],
            /,
            *,
            header: str,
            as_type: HeaderType[T, Literal[True], Literal[False]],
            all: Literal[True],
        ) -> ListReference[Self, NullReference[Self, T]]: ...
        @overload
        @classmethod
        def header[T](
            cls: type[Self],
            /,
            *,
            header: str,
            as_type: HeaderType[T, Literal[True], Literal[True]],
            all: Literal[True],
        ) -> ListReference[Self, NullListReference[Self, T]]: ...

    def header[T, Ta: TypeAliasType](  # pyright: ignore[reportInconsistentOverload]
        self: Self | None = None,  # pyright: ignore[reportSelfClsDefault]
        /,
        *,
        header: str,
        as_type: HeaderType[T, bool, bool] | None = None,  # pyright: ignore[reportRedeclaration]
        all: bool = False,  # noqa: A002
    ) -> (
        Reference["Email", T]
        | ListReference["Email", T]
        | NullReference["Email", T]
        | NullListReference["Email", T]
        | Reference["Email", Ta]
        | ListReference["Email", Ta]
        | NullReference["Email", Ta]
        | NullListReference["Email", Ta]
        | T
        | list[T]
        | list[str]
        | str
        | Ta
        | None
    ):
        """
        Name a header in one of its forms, or read its value (RFC 8621, 4.1.2).

        On the class, it is the property to fetch: pass
        ``Email.header(header=Header.TO, as_type=Addresses)`` in ``properties``, and
        ``header:To:asAddresses`` is fetched. On an email fetched with it, it gives the
        value, typed by the form: of the header's last instance, or None if the
        message has none; with ``all=True``, a list of every instance's. Without
        ``as_type``, the value is the raw text.
        """
        if as_type is None:
            as_type: HeaderType[T, bool, bool] = HeaderType(
                "Raw", str, nullable=False, listed=False
            )  # pyright: ignore[reportAssignmentType]

        type_name = as_type.srv_type
        attribute = f"header:{header}:as{type_name}" + (":all" if all else "")

        if self is not None:
            # An instance's value as RFC 8621 (section 4.1.2) gives the form: a
            # list of py_type if listed, null if nullable and it doesn't parse.
            value_type: Any = as_type.py_type
            if as_type.listed:
                value_type = list[value_type]
            if as_type.nullable:
                value_type = value_type | None
            # One per instance with :all, maybe none; without, the last instance,
            # or null if the message hasn't the header (section 4.1.3).
            value_type = list[value_type] if all else value_type | None
            # Unset if it wasn't fetched, as is any property /get left out
            value = _read(self, attribute, DataTypeMeta.UNSET)  # pyright: ignore[reportAny]
            return TypeAdapter[Any](value_type).validate_python(value)  # pyright: ignore[reportAny]

        if not all:
            # The last instance, or null if the message hasn't the header
            if as_type.listed:
                return NullListReference["Email", as_type.py_type](
                    as_type.py_type, attr_name=attribute
                )
            return NullReference["Email", as_type.py_type](
                as_type.py_type, attr_name=attribute
            )

        # Every instance, each null if the form is when it doesn't parse
        if as_type.listed and as_type.nullable:
            ref = NullListReference["Email", as_type.py_type](
                as_type.py_type, attr_name=attribute
            )
        elif as_type.listed:
            ref = ListReference["Email", as_type.py_type](
                as_type.py_type, attr_name=attribute
            )
        elif as_type.nullable:
            ref = NullReference["Email", as_type.py_type](
                as_type.py_type, attr_name=attribute
            )
        else:
            ref = Reference["Email", as_type.py_type](
                as_type.py_type, attr_name=attribute
            )

        return ListReference(ref, attr_name=attribute)


class EmailBodyPart(DataType, _HeaderMixin):  # pyright: ignore[reportUnsafeMultipleInheritance]
    """
    A part of the message's MIME structure (RFC 8621, section 4.1.4).

    `blob_id` downloads its content. A text part's `part_id` is its key in
    `Email.body_values`, which a ``fetch_*_body_values`` argument fills in.
    """

    type: Reference[Self, str] = Reference(str)
    part_id: NullReference[Self, str] = NullReference(str, default=None)
    blob_id: NullReference[Self, ID] = NullReference(ID, default=None)
    size: Reference[Self, int] = Reference(int, init=False)
    headers: ListReference[Self, EmailHeader] = ListReference(
        EmailHeader, default_factory=list
    )
    name: NullReference[Self, str] = NullReference(str, default=None)
    charset: NullReference[Self, str] = NullReference(str, default=None)
    disposition: NullReference[Self, str] = NullReference(str, default=None)
    cid: NullReference[Self, str] = NullReference(str, default=None)
    language: NullListReference[Self, str] = NullListReference(str, default=None)
    location: NullReference[Self, str] = NullReference(str, default=None)
    sub_parts: NullListReference[Self, "EmailBodyPart"] = NullListReference(
        Self, default=Self
    )


class EmailBodyValue(DataType):
    """The decoded text of a body part (RFC 8621, section 4.1.4)."""

    value: Reference[Self, str] = Reference(str)
    is_encoding_problem: Reference[Self, bool] = Reference(bool, init=False)
    is_truncated: Reference[Self, bool] = Reference(bool, init=False)


class EmailImport(DataType):
    """One message for ``Email/import`` (RFC 8621, section 4.8): an uploaded blob."""

    blob_id: Reference[Self, ID] = Reference(ID)
    mailbox_ids: DictReference[Self, ID, bool] = DictReference(ID, bool)
    keywords: DictReference[Self, str, bool] = DictReference(
        str, bool, default_factory=dict
    )
    received_at: NullReference[Self, dt.datetime] = NullReference(
        dt.datetime, default=None
    )


class Email(  # pyright: ignore[reportUnsafeMultipleInheritance]
    GettableData,
    ChangableData,
    QueryableData,
    QueryChangableData,
    SettableData,
    CopyableData,
    DataType,
    _HeaderMixin,
):
    """
    An email in the mail store (RFC 8621, section 4).

    Its properties are what ``properties`` fetches: ``[Email.subject, Email.from_]``.
    The class methods that return a `~jmapy.orm.filtering.FilterCondition` are the
    filter conditions of section 4.4.1, which ``and_``, ``or_`` and ``not_`` from
    `jmapy.orm` combine. Their dates must be timezone-aware.
    """

    id: Reference[Self, ID] = Reference(ID, init=False)
    blob_id: Reference[Self, ID] = Reference(ID, init=False)
    thread_id: Reference[Self, ID] = Reference(ID, init=False)
    mailbox_ids: DictReference[Self, ID, bool] = DictReference(ID, bool)
    keywords: DictReference[Self, str, bool] = DictReference(
        str, bool, default_factory=dict
    )
    size: Reference[Self, int] = Reference(int, init=False)
    received_at: Reference[Self, dt.datetime] = Reference(dt.datetime, init=False)
    headers: ListReference[Self, EmailHeader] = ListReference(
        EmailHeader, default_factory=list
    )

    message_id: NullListReference[Self, str] = NullListReference(str, default=None)
    in_reply_to: NullListReference[Self, str] = NullListReference(str, default=None)
    references: NullListReference[Self, str] = NullListReference(str, default=None)
    sender: NullListReference[Self, EmailAddress] = NullListReference(
        EmailAddress, default=None
    )
    from_: NullListReference[Self, EmailAddress] = NullListReference(
        EmailAddress, default=None
    )
    to: NullListReference[Self, EmailAddress] = NullListReference(
        EmailAddress, default=None
    )
    cc: NullListReference[Self, EmailAddress] = NullListReference(
        EmailAddress, default=None
    )
    bcc: NullListReference[Self, EmailAddress] = NullListReference(
        EmailAddress, default=None
    )
    reply_to: NullListReference[Self, EmailAddress] = NullListReference(
        EmailAddress, default=None
    )
    subject: NullReference[Self, str] = NullReference(str, default=None)
    sent_at: NullReference[Self, dt.datetime] = NullReference(dt.datetime, default=None)

    body_structure: Reference[Self, EmailBodyPart] = Reference(
        EmailBodyPart, default=None
    )
    body_values: DictReference[Self, str, EmailBodyValue] = DictReference(
        str, EmailBodyValue, default_factory=dict
    )
    text_body: ListReference[Self, EmailBodyPart] = ListReference(
        EmailBodyPart, default_factory=list
    )
    html_body: ListReference[Self, EmailBodyPart] = ListReference(
        EmailBodyPart, default_factory=list
    )
    attachments: ListReference[Self, EmailBodyPart] = ListReference(
        EmailBodyPart, default_factory=list
    )
    has_attachment: Reference[Self, bool] = Reference(bool, init=False)
    preview: Reference[Self, str] = Reference(str, init=False)

    @override
    @classmethod
    def get(  # pyright: ignore[reportIncompatibleMethodOverride]
        cls,
        ids: Iterable[ID] | ListReference[Any, ID] | None = None,
        properties: Iterable[str | ReferenceBase[Self, Any]]
        | ListReference[Any, str]
        | None = None,
        account_id: ID | Reference[Any, ID] | DEFAULT_ACCOUNT = DEFAULT,
        body_properties: list[str] | ListReference[Any, str] | None = None,
        fetch_text_body_values: bool | Reference[Any, bool] | None = None,
        fetch_html_body_values: bool | Reference[Any, bool] | None = None,
        fetch_all_body_values: bool | Reference[Any, bool] | None = None,
        max_body_value_bytes: int | Reference[Any, int] | None = None,
    ) -> MethodChain[GetResponse[Self]]:
        """
        Fetch emails by id (``Email/get``, RFC 8621, section 4.2).

        ``body_properties`` are the properties fetched of each `EmailBodyPart`. The
        ``fetch_*_body_values`` arguments fill `body_values` in with the decoded
        text of the text, HTML or all text parts, each cut at
        ``max_body_value_bytes``.
        """
        method_name = f"{cls.__name__}/get"

        if isinstance(properties, Iterable):
            properties = [
                prop if isinstance(prop, str) else prop.attr_name for prop in properties
            ]

        return MethodChain[GetResponse[Self]](
            [
                MethodCall(
                    method_name,
                    {
                        **bind_arg("accountId", account_id),
                        **bind_arg("ids", ids, keep_none=True),
                        **bind_arg("properties", properties),
                        **bind_arg("bodyProperties", body_properties),
                        **bind_arg("fetchTextBodyValues", fetch_text_body_values),
                        **bind_arg("fetchHTMLBodyValues", fetch_html_body_values),
                        **bind_arg("fetchAllBodyValues", fetch_all_body_values),
                        **bind_arg("maxBodyValueBytes", max_body_value_bytes),
                    },
                    cls.__new_call_id__(),
                    GetResponse[cls],
                    None,
                )
            ]
        )

    @override
    @classmethod
    def query(
        cls,
        filter: FilterOperator | FilterCondition | None = None,
        sort: Iterable[Comparator | QueryableData.QSortableReference] | None = None,
        position: int | None = None,
        anchor: ID | None = None,
        anchor_offset: int | None = None,
        limit: int | None = None,
        calculate_total: bool | None = None,
        account_id: ID | Reference[Any, ID] | DEFAULT_ACCOUNT = DEFAULT,
        collapse_threads: bool | Reference[Any, bool] | None = None,
    ) -> MethodChain[QueryResponse]:
        """
        Find emails (``Email/query``, RFC 8621, section 4.4).

        With ``collapse_threads``, an email of a thread that an earlier one in the
        results is in is left out.
        """
        method_name = f"{cls.__name__}/query"

        if sort is not None:
            resolved_sort = [
                (item if isinstance(item, Comparator) else Comparator(item.attr_name))
                for item in sort
            ]
        else:
            resolved_sort = None

        return MethodChain(
            [
                MethodCall(
                    method_name,
                    {
                        **bind_arg("accountId", account_id),
                        **bind_arg("filter", filter),
                        **bind_arg("sort", resolved_sort),
                        **bind_arg("position", position),
                        **bind_arg("anchor", anchor),
                        **bind_arg("anchorOffset", anchor_offset),
                        **bind_arg("limit", limit),
                        **bind_arg("calculateTotal", calculate_total),
                        **bind_arg("collapseThreads", collapse_threads),
                    },
                    cls.__new_call_id__(),
                    QueryResponse,
                    None,
                )
            ]
        )

    @classmethod
    def in_mailbox(cls, mailbox_id: str) -> FilterCondition:
        """Match emails in the mailbox `mailbox_id`."""
        return FilterCondition("inMailbox", mailbox_id)

    @classmethod
    def in_mailbox_other_than(cls, *mailbox_ids: str) -> FilterCondition:
        """Match emails in a mailbox other than these."""
        return FilterCondition("inMailboxOtherThan", mailbox_ids)

    # Filter dates are UTCDates (RFC 8620, section 1.4), with any fraction of a
    # second kept: "before" and "after" compare to the instant given.
    @classmethod
    def before(cls, before_date: dt.datetime) -> FilterCondition:
        """Match emails received before `before_date`."""
        return FilterCondition("before", utc_date(before_date))

    @classmethod
    def after(cls, after_date: dt.datetime) -> FilterCondition:
        """Match emails received at or after `after_date`."""
        return FilterCondition("after", utc_date(after_date))

    @classmethod
    def min_size(cls, min_size: int) -> FilterCondition:
        """Match emails of `min_size` octets or more."""
        return FilterCondition("minSize", min_size)

    @classmethod
    def max_size(cls, max_size: int) -> FilterCondition:
        """Match emails of fewer than `max_size` octets."""
        return FilterCondition("maxSize", max_size)

    @classmethod
    def all_in_thread_have_keyword(cls, keyword: str) -> FilterCondition:
        """Match emails whose thread's emails all have `keyword`."""
        return FilterCondition("allInThreadHaveKeyword", keyword)

    @classmethod
    def some_in_thread_have_keyword(cls, keyword: str) -> FilterCondition:
        """Match emails whose thread has an email with `keyword`."""
        return FilterCondition("someInThreadHaveKeyword", keyword)

    @classmethod
    def none_in_thread_have_keyword(cls, keyword: str) -> FilterCondition:
        """Match emails whose thread has no email with `keyword`."""
        return FilterCondition("noneInThreadHaveKeyword", keyword)

    @classmethod
    def has_keyword(cls, keyword: str) -> FilterCondition:
        """Match emails with `keyword`."""
        return FilterCondition("hasKeyword", keyword)

    @classmethod
    def not_keyword(cls, keyword: str) -> FilterCondition:
        """Match emails without `keyword`."""
        return FilterCondition("notKeyword", keyword)

    @classmethod
    def text_contains(cls, text: str) -> FilterCondition:
        """Match emails with `text` in From, To, Cc, Bcc, Subject or body (``text``)."""
        return FilterCondition("text", text)

    @classmethod
    def body_contains(cls, text: str) -> FilterCondition:
        """Match emails with `text` in the body (``body``)."""
        return FilterCondition("body", text)

    @classmethod
    def with_attachment(cls, has: bool) -> FilterCondition:
        """Match emails with an attachment, or with False none (``hasAttachment``)."""
        return FilterCondition("hasAttachment", has)

    @classmethod
    def from_contains(cls, text: str) -> FilterCondition:
        """Match emails with `text` in the From header (``from``)."""
        return FilterCondition("from", text)

    @classmethod
    def to_contains(cls, text: str) -> FilterCondition:
        """Match emails with `text` in the To header (``to``)."""
        return FilterCondition("to", text)

    @classmethod
    def cc_contains(cls, text: str) -> FilterCondition:
        """Match emails with `text` in the Cc header (``cc``)."""
        return FilterCondition("cc", text)

    @classmethod
    def bcc_contains(cls, text: str) -> FilterCondition:
        """Match emails with `text` in the Bcc header (``bcc``)."""
        return FilterCondition("bcc", text)

    @classmethod
    def subject_contains(cls, text: str) -> FilterCondition:
        """Match emails with `text` in the subject (``subject``)."""
        return FilterCondition("subject", text)

    _UNSET = object()  # pyright: ignore[reportUnannotatedClassAttribute]

    @classmethod
    def header_contains(
        cls,
        header_name: str,
        header_value: Any = _UNSET,  # pyright: ignore[reportAny]  # noqa: ANN401
    ) -> FilterCondition:
        """
        Match emails with the header `header_name` (``header``).

        With `header_value`, its value must contain that text.
        """
        if header_value is cls._UNSET:
            header_arr = [header_name]
        else:
            header_arr = [header_name, header_value]

        return FilterCondition("header", header_arr)

    @override
    @classmethod
    def query_changes(
        cls,
        since_query_state: str,
        filter: FilterOperator | FilterCondition | None = None,
        # As Email.query's: QCSortableReference refers to QueryChangableData
        # itself, so takes no Email property
        sort: Iterable[Comparator | QueryableData.QSortableReference] | None = None,
        max_changes: int | None = None,
        up_to_id: ID | None = None,
        calculate_total: bool | None = None,
        account_id: ID | Reference[Any, ID] | DEFAULT_ACCOUNT = DEFAULT,
        collapse_threads: bool | Reference[Any, bool] | None = None,
    ) -> MethodChain[QueryChangesResponse[Self]]:
        """Get how an `Email.query`'s results changed (``Email/queryChanges``)."""
        method_name = f"{cls.__name__}/queryChanges"

        if sort is not None:
            resolved_sort = [
                (item if isinstance(item, Comparator) else Comparator(item.attr_name))
                for item in sort
            ]
        else:
            resolved_sort = None

        return MethodChain(
            [
                MethodCall(
                    method_name,
                    {
                        **bind_arg("accountId", account_id),
                        **bind_arg("filter", filter),
                        **bind_arg("sort", resolved_sort),
                        **bind_arg("sinceQueryState", since_query_state),
                        **bind_arg("maxChanges", max_changes),
                        **bind_arg("upToId", up_to_id),
                        **bind_arg("calculateTotal", calculate_total),
                        **bind_arg("collapseThreads", collapse_threads),
                    },
                    cls.__new_call_id__(),
                    QueryChangesResponse[cls],
                    None,
                )
            ]
        )

    @classmethod
    def import_(
        cls,
        emails: Mapping[ID, EmailImport] | DictReference[Any, ID, EmailImport],
        if_in_state: str | Reference[Any, str] | None = None,
        account_id: ID | Reference[Any, ID] | DEFAULT_ACCOUNT = DEFAULT,
    ) -> MethodChain["EmailImportResponse"]:
        """
        Turn uploaded RFC 5322 blobs into emails exactly as they are (``Email/import``).

        Unlike ``Email/set``, every header of the message is kept, including its own
        Message-ID. Keys of ``emails`` are creation ids; the response maps them to the
        new emails' ``id``, ``blob_id``, ``thread_id`` and ``size``.
        """
        return MethodChain(
            [
                MethodCall(
                    f"{cls.__name__}/import",
                    {
                        **bind_arg("accountId", account_id),
                        **bind_arg("ifInState", if_in_state),
                        **bind_arg("emails", emails),
                    },
                    cls.__new_call_id__(),
                    EmailImportResponse,
                    None,
                )
            ]
        )

    @classmethod
    def parse(
        cls,
        blob_ids: Iterable[ID] | ReferenceBase[Any, list[ID]],
        properties: Iterable[str | ReferenceBase[Self, Any]]
        | ListReference[Any, str]
        | None = None,
        body_properties: list[str] | ListReference[Any, str] | None = None,
        fetch_text_body_values: bool | Reference[Any, bool] | None = None,
        fetch_html_body_values: bool | Reference[Any, bool] | None = None,
        fetch_all_body_values: bool | Reference[Any, bool] | None = None,
        max_body_value_bytes: int | Reference[Any, int] | None = None,
        account_id: ID | Reference[Any, ID] | DEFAULT_ACCOUNT = DEFAULT,
    ) -> MethodChain["EmailParseResponse"]:
        """
        Read blobs as messages without importing them (``Email/parse``).

        Such as attached messages, by the blobId of their part. Its arguments are
        ``Email/get``'s, with ``blob_ids`` for ``ids`` (RFC 8621, section 4.9).
        """
        if isinstance(properties, Iterable):
            properties = [
                prop if isinstance(prop, str) else prop.attr_name for prop in properties
            ]

        return MethodChain(
            [
                MethodCall(
                    f"{cls.__name__}/parse",
                    {
                        **bind_arg("accountId", account_id),
                        **bind_arg("blobIds", blob_ids),
                        **bind_arg("properties", properties),
                        **bind_arg("bodyProperties", body_properties),
                        **bind_arg("fetchTextBodyValues", fetch_text_body_values),
                        **bind_arg("fetchHTMLBodyValues", fetch_html_body_values),
                        **bind_arg("fetchAllBodyValues", fetch_all_body_values),
                        **bind_arg("maxBodyValueBytes", max_body_value_bytes),
                    },
                    cls.__new_call_id__(),
                    EmailParseResponse,
                    None,
                )
            ]
        )


class ParsedEmail(Email):
    """
    An email Email/parse read from a blob, which isn't in the mail store.

    So its id, mailboxIds, keywords and receivedAt are null if asked for, and its
    threadId too unless the server can tell its thread (RFC 8621, section 4.9).
    """

    id: NullReference[Self, ID] = NullReference(ID, init=False)  # pyright: ignore[reportIncompatibleVariableOverride]
    thread_id: NullReference[Self, ID] = NullReference(ID, init=False)  # pyright: ignore[reportIncompatibleVariableOverride]
    mailbox_ids: NullDictReference[Self, ID, bool] = NullDictReference(ID, bool)  # pyright: ignore[reportIncompatibleVariableOverride]
    keywords: NullDictReference[Self, str, bool] = NullDictReference(str, bool)  # pyright: ignore[reportIncompatibleVariableOverride]
    received_at: NullReference[Self, dt.datetime] = NullReference(  # pyright: ignore[reportIncompatibleVariableOverride]
        dt.datetime, init=False
    )


@final
class EmailParseResponse(_DataType):
    """The result of ``Email/parse``: by blob id, each null if there are none."""

    account_id = Reference[Self, ID](ID)
    parsed = NullDictReference[Self, ID, ParsedEmail](ID, ParsedEmail, default=None)
    not_parsable = NullListReference[Self, ID](ID, default=None)
    not_found = NullListReference[Self, ID](ID, default=None)


@final
class EmailImportResponse(_DataType):
    """The result of ``Email/import``: created emails and the ones refused."""

    account_id = Reference[Self, ID](ID)
    old_state = NullReference[Self, str | None](str | None, default=None)
    new_state = Reference[Self, str](str)
    created = NullDictReference[Self, ID, Email](ID, Email, default=None)
    not_created = NullDictReference[Self, ID, SetError](ID, SetError, default=None)
