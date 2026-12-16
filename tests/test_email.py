# Copyright (c) 2026 Nathan Zilora
# SPDX-License-Identifier: MIT

import datetime as dt
from collections.abc import Callable
from typing import Any, cast

import pytest
from jmapy.orm import GetResponse, ListReference, NullListReference, NullReference
from jmapy.orm.base import DEFAULT, ReferenceBase
from jmapy.orm.filtering import Comparator, FilterCondition
from jmapy.orm.query import QueryResponse
from jmapy.orm.query_changes import QueryChangesResponse
from pydantic import TypeAdapter

from jmapy.capability.mail import (
    Email,
    EmailImport,
    EmailImportResponse,
    EmailParseResponse,
    ParsedEmail,
)
from jmapy.capability.mail.email import (
    Addresses,
    Date,
    EmailAddress,
    GroupedAddresses,
    Header,
    Keywords,
    MessageIds,
    Text,
    URLs,
)

UTC = dt.UTC
CEST = dt.timezone(dt.timedelta(hours=2))


def parse_email(data: dict[str, Any]) -> Email:
    """Return the email an Email/get response holds, as the session parses it."""
    response = {"accountId": "a1", "state": "s1", "notFound": [], "list": [data]}
    (email,) = TypeAdapter(GetResponse[Email]).validate_python(response).list
    return email


def test_get_asks_for_properties_by_their_names() -> None:
    (call,) = Email.get(
        ids=["E1", "E2"],
        properties=["id", Email.from_, Email.header(header=Header.DATE, as_type=Date)],
        account_id="a2",
        body_properties=["partId", "type"],
        fetch_text_body_values=True,
        fetch_html_body_values=False,
        fetch_all_body_values=False,
        max_body_value_bytes=256,
    ).calls
    assert call.method_name == "Email/get"
    assert call.resp_cls is GetResponse[Email]
    assert call.args == {
        "accountId": "a2",
        "ids": ["E1", "E2"],
        "properties": ["id", "from", "header:Date:asDate"],
        "bodyProperties": ["partId", "type"],
        "fetchTextBodyValues": True,
        "fetchHTMLBodyValues": False,
        "fetchAllBodyValues": False,
        "maxBodyValueBytes": 256,
    }


def test_get_without_arguments_asks_for_every_email() -> None:
    (call,) = Email.get().calls
    # ids is sent as null, which asks for all of them
    assert call.args == {"accountId": DEFAULT, "ids": None}


def test_query_sorts_by_comparators_and_properties() -> None:
    (call,) = Email.query(
        filter=Email.in_mailbox("M1"),
        sort=[Comparator("size", is_ascending=False), Email.received_at],
        position=10,
        anchor="E5",
        anchor_offset=-2,
        limit=20,
        calculate_total=True,
        collapse_threads=True,
    ).calls
    assert call.method_name == "Email/query"
    assert call.resp_cls is QueryResponse
    assert call.args == {
        "accountId": DEFAULT,
        "filter": {"inMailbox": "M1"},
        "sort": [
            {"property": "size", "isAscending": False},
            {"property": "receivedAt"},
        ],
        "position": 10,
        "anchor": "E5",
        "anchorOffset": -2,
        "limit": 20,
        "calculateTotal": True,
        "collapseThreads": True,
    }


def test_query_without_arguments_sends_only_the_account() -> None:
    assert Email.query().calls[0].args == {"accountId": DEFAULT}


def test_query_changes_since_a_query_state() -> None:
    (call,) = Email.query_changes(
        "q7",
        filter=Email.has_keyword(Keywords.FLAGGED),
        sort=[Email.subject, Comparator("receivedAt")],
        max_changes=50,
        up_to_id="E9",
        calculate_total=False,
        collapse_threads=False,
    ).calls
    assert call.method_name == "Email/queryChanges"
    assert call.resp_cls is QueryChangesResponse[Email]
    assert call.args == {
        "accountId": DEFAULT,
        "filter": {"hasKeyword": "$flagged"},
        "sort": [{"property": "subject"}, {"property": "receivedAt"}],
        "sinceQueryState": "q7",
        "maxChanges": 50,
        "upToId": "E9",
        "calculateTotal": False,
        "collapseThreads": False,
    }


def test_query_changes_without_a_sort() -> None:
    assert Email.query_changes("q7").calls[0].args == {
        "accountId": DEFAULT,
        "sinceQueryState": "q7",
    }


FILTERS: dict[str, tuple[Callable[[], FilterCondition], dict[str, object]]] = {
    "inMailbox": (lambda: Email.in_mailbox("M1"), {"inMailbox": "M1"}),
    "inMailboxOtherThan": (
        lambda: Email.in_mailbox_other_than("M1", "M2"),
        {"inMailboxOtherThan": ("M1", "M2")},
    ),
    "before": (
        lambda: Email.before(dt.datetime(2026, 10, 7, 12, tzinfo=CEST)),
        {"before": "2026-10-07T10:00:00Z"},
    ),
    "after": (
        lambda: Email.after(dt.datetime(2026, 10, 7, 10, tzinfo=UTC)),
        {"after": "2026-10-07T10:00:00Z"},
    ),
    # Cut to the second, "before" would miss the half second before it
    "before, with a fraction of a second": (
        lambda: Email.before(dt.datetime(2026, 10, 7, 12, 0, 0, 500000, tzinfo=CEST)),
        {"before": "2026-10-07T10:00:00.500000Z"},
    ),
    "minSize": (lambda: Email.min_size(1024), {"minSize": 1024}),
    "maxSize": (lambda: Email.max_size(4096), {"maxSize": 4096}),
    "allInThreadHaveKeyword": (
        lambda: Email.all_in_thread_have_keyword(Keywords.SEEN),
        {"allInThreadHaveKeyword": "$seen"},
    ),
    "someInThreadHaveKeyword": (
        lambda: Email.some_in_thread_have_keyword(Keywords.FLAGGED),
        {"someInThreadHaveKeyword": "$flagged"},
    ),
    "noneInThreadHaveKeyword": (
        lambda: Email.none_in_thread_have_keyword(Keywords.JUNK),
        {"noneInThreadHaveKeyword": "$junk"},
    ),
    "hasKeyword": (lambda: Email.has_keyword(Keywords.DRAFT), {"hasKeyword": "$draft"}),
    "notKeyword": (lambda: Email.not_keyword(Keywords.SEEN), {"notKeyword": "$seen"}),
    "text": (lambda: Email.text_contains("invoice"), {"text": "invoice"}),
    "body": (lambda: Email.body_contains("invoice"), {"body": "invoice"}),
    "hasAttachment": (lambda: Email.with_attachment(has=True), {"hasAttachment": True}),
    "from": (lambda: Email.from_contains("bob"), {"from": "bob"}),
    "to": (lambda: Email.to_contains("alice"), {"to": "alice"}),
    "cc": (lambda: Email.cc_contains("carol"), {"cc": "carol"}),
    "bcc": (lambda: Email.bcc_contains("dave"), {"bcc": "dave"}),
    "subject": (lambda: Email.subject_contains("Invoice"), {"subject": "Invoice"}),
    "header present": (
        lambda: Email.header_contains("List-Id"),
        {"header": ["List-Id"]},
    ),
    "header containing": (
        lambda: Email.header_contains("List-Id", "announce"),
        {"header": ["List-Id", "announce"]},
    ),
    "header containing None": (
        lambda: Email.header_contains("List-Id", None),
        {"header": ["List-Id", None]},
    ),
}


@pytest.mark.parametrize("name", FILTERS)
def test_filter_conditions(name: str) -> None:
    condition, expected = FILTERS[name]
    assert condition().to_dict() == expected


@pytest.mark.parametrize("bound", [Email.before, Email.after])
def test_filter_dates_must_have_a_time_zone(
    bound: Callable[[dt.datetime], FilterCondition],
) -> None:
    naive = dt.datetime(2026, 10, 7, 10)  # noqa: DTZ001
    with pytest.raises(ValueError, match="timezone-aware"):
        _ = bound(naive)


def test_import_sends_the_uploaded_blobs() -> None:
    props = EmailImport(
        blob_id="B1",
        mailbox_ids={"M1": True},
        keywords={Keywords.SEEN: True},
        received_at=dt.datetime(2026, 10, 7, 12, tzinfo=CEST),
    )
    (call,) = Email.import_({"k1": props}, if_in_state="s4", account_id="a1").calls
    assert call.method_name == "Email/import"
    assert call.resp_cls is EmailImportResponse
    assert call.args == {
        "accountId": "a1",
        "ifInState": "s4",
        "emails": {
            "k1": {
                "blobId": "B1",
                "mailboxIds": {"M1": True},
                "keywords": {"$seen": True},
                "receivedAt": "2026-10-07T10:00:00Z",
            },
        },
    }


def test_import_leaves_out_what_is_not_given() -> None:
    props = EmailImport(blob_id="B1", mailbox_ids={"M1": True})
    assert Email.import_({"k1": props}).calls[0].args == {
        "accountId": DEFAULT,
        "emails": {"k1": {"blobId": "B1", "mailboxIds": {"M1": True}}},
    }


def test_import_response() -> None:
    response = TypeAdapter(EmailImportResponse).validate_python(
        {
            "accountId": "a1",
            "oldState": "s4",
            "newState": "s5",
            "created": {
                "k1": {"id": "E1", "blobId": "B1", "threadId": "T1", "size": 1200},
            },
            "notCreated": {"k2": {"type": "blobNotFound"}},
        },
    )
    assert (response.account_id, response.old_state, response.new_state) == (
        "a1",
        "s4",
        "s5",
    )
    assert response.created is not None
    created = response.created["k1"]
    assert (created.id, created.blob_id, created.thread_id, created.size) == (
        "E1",
        "B1",
        "T1",
        1200,
    )
    assert response.not_created is not None
    refused = response.not_created["k2"]
    assert (refused.type, refused.description) == ("blobNotFound", None)


def test_import_response_without_changes() -> None:
    response = TypeAdapter(EmailImportResponse).validate_python(
        {"accountId": "a1", "newState": "s5"},
    )
    assert (response.old_state, response.created, response.not_created) == (
        None,
        None,
        None,
    )


def test_parse_reads_blobs_as_email_get_reads_emails() -> None:
    (call,) = Email.parse(
        ["B1", "B2"],
        properties=[Email.subject, Email.from_, "bodyValues"],
        body_properties=["partId", "type"],
        fetch_text_body_values=True,
        fetch_html_body_values=False,
        fetch_all_body_values=False,
        max_body_value_bytes=256,
        account_id="a1",
    ).calls
    assert call.method_name == "Email/parse"
    assert call.resp_cls is EmailParseResponse
    assert call.args == {
        "accountId": "a1",
        "blobIds": ["B1", "B2"],
        "properties": ["subject", "from", "bodyValues"],
        "bodyProperties": ["partId", "type"],
        "fetchTextBodyValues": True,
        "fetchHTMLBodyValues": False,
        "fetchAllBodyValues": False,
        "maxBodyValueBytes": 256,
    }


def test_parse_without_arguments_sends_the_blobs() -> None:
    assert Email.parse(["B1"]).calls[0].args == {
        "accountId": DEFAULT,
        "blobIds": ["B1"],
    }


def test_parse_response() -> None:
    response = TypeAdapter(EmailParseResponse).validate_python(
        {
            "accountId": "a1",
            "parsed": {
                "B1": {
                    # Null, as the email isn't in the store (RFC 8621, 4.9)
                    "id": None,
                    "threadId": None,
                    "mailboxIds": None,
                    "keywords": None,
                    "receivedAt": None,
                    "subject": "Fwd: Plans",
                },
            },
            "notParsable": ["B2"],
            "notFound": ["B3"],
        },
    )
    assert response.account_id == "a1"
    assert response.parsed is not None
    parsed = response.parsed["B1"]
    assert isinstance(parsed, ParsedEmail)
    assert (parsed.id, parsed.thread_id, parsed.mailbox_ids) == (None, None, None)
    assert (parsed.keywords, parsed.received_at) == (None, None)
    assert parsed.subject == "Fwd: Plans"
    assert (response.not_parsable, response.not_found) == (["B2"], ["B3"])


def test_parse_response_with_nothing_to_report() -> None:
    response = TypeAdapter(EmailParseResponse).validate_python(
        {"accountId": "a1", "parsed": None, "notParsable": None, "notFound": None},
    )
    assert (response.parsed, response.not_parsable, response.not_found) == (
        None,
        None,
        None,
    )


HEADER_REFERENCES: dict[
    str, tuple[Callable[[], ReferenceBase[Any, Any]], str, type]
] = {
    # One instance is null if the message hasn't the header (RFC 8621, 4.1.3)
    "Raw": (
        lambda: Email.header(header="X-Spam"),
        "header:X-Spam:asRaw",
        NullReference,
    ),
    "Text": (
        lambda: Email.header(header=Header.SUBJECT, as_type=Text),
        "header:Subject:asText",
        NullReference,
    ),
    "Addresses": (
        lambda: Email.header(header=Header.TO, as_type=Addresses),
        "header:To:asAddresses",
        NullListReference,
    ),
    "GroupedAddresses": (
        lambda: Email.header(header=Header.TO, as_type=GroupedAddresses),
        "header:To:asGroupedAddresses",
        NullListReference,
    ),
    "Date": (
        lambda: Email.header(header=Header.DATE, as_type=Date),
        "header:Date:asDate",
        NullReference,
    ),
    "MessageIds": (
        lambda: Email.header(header=Header.REFERENCES, as_type=MessageIds),
        "header:References:asMessageIds",
        NullListReference,
    ),
    "URLs": (
        lambda: Email.header(header=Header.LIST_POST, as_type=URLs),
        "header:List-Post:asURLs",
        NullListReference,
    ),
    # Every instance: a list, maybe empty, of each one's value
    "Raw, all": (
        lambda: Email.header(header="X-Spam", all=True),
        "header:X-Spam:asRaw:all",
        ListReference,
    ),
    "Addresses, all": (
        lambda: Email.header(header=Header.RESENT_TO, as_type=Addresses, all=True),
        "header:Resent-To:asAddresses:all",
        ListReference,
    ),
    "Date, all": (
        lambda: Email.header(header=Header.RESENT_DATE, as_type=Date, all=True),
        "header:Resent-Date:asDate:all",
        ListReference,
    ),
    "MessageIds, all": (
        lambda: Email.header(header=Header.REFERENCES, as_type=MessageIds, all=True),
        "header:References:asMessageIds:all",
        ListReference,
    ),
}


@pytest.mark.parametrize("form", HEADER_REFERENCES)
def test_header_properties(form: str) -> None:
    reference, name, kind = HEADER_REFERENCES[form]
    made = reference()
    assert made.attr_name == name
    assert type(made) is kind


def test_header_values_of_a_fetched_email() -> None:
    email = parse_email(
        {
            "id": "E1",
            "header:X-Spam:asRaw": " yes",
            "header:X-Spam:asRaw:all": [" yes", " no"],
            "header:Subject:asText": "Hello",
            "header:Date:asDate": "2026-10-07T12:00:00+02:00",
            "header:References:asMessageIds": ["a@example.com", "b@example.com"],
        },
    )
    assert email.header(header="X-Spam") == " yes"
    assert email.header(header="X-Spam", all=True) == [" yes", " no"]
    assert email.header(header=Header.SUBJECT, as_type=Text) == "Hello"
    assert email.header(header=Header.DATE, as_type=Date) == dt.datetime(
        2026,
        10,
        7,
        10,
        tzinfo=UTC,
    )
    assert email.header(header=Header.REFERENCES, as_type=MessageIds) == [
        "a@example.com",
        "b@example.com",
    ]


def addresses(value: object) -> list[tuple[str | None, str]]:
    """Return the names and addresses of an Addresses form's value."""
    assert isinstance(value, list)
    return [(a.name, a.email) for a in cast("list[EmailAddress]", value)]


HEADER_VALUES: dict[str, tuple[Callable[[Email], object], object]] = {
    "an absent header, as Raw": (lambda e: e.header(header="X-Absent"), None),
    "an absent header, as Text": (
        lambda e: e.header(header="X-Absent", as_type=Text),
        None,
    ),
    "an absent header, all": (lambda e: e.header(header="X-Absent", all=True), []),
    "Addresses": (
        lambda e: addresses(e.header(header=Header.TO, as_type=Addresses)),
        [("Bob", "bob@example.com"), (None, "carol@example.com")],
    ),
    "Addresses, all": (
        lambda e: [
            addresses(value)
            for value in e.header(header=Header.RESENT_TO, as_type=Addresses, all=True)
        ],
        [[("Bob", "bob@example.com")], []],
    ),
    "GroupedAddresses": (
        lambda e: [
            (group.name, addresses(group.addresses))
            for group in e.header(header=Header.TO, as_type=GroupedAddresses) or []
        ],
        [("Team", [("Bob", "bob@example.com")]), (None, [(None, "carol@example.com")])],
    ),
    "a Date that doesn't parse": (
        lambda e: e.header(header=Header.DATE, as_type=Date),
        None,
    ),
    "URLs": (
        lambda e: e.header(header=Header.LIST_POST, as_type=URLs),
        ["mailto:list@example.com"],
    ),
    "URLs of an absent header": (
        lambda e: e.header(header=Header.LIST_HELP, as_type=URLs),
        None,
    ),
    "MessageIds, all, one null": (
        lambda e: e.header(header=Header.IN_REPLY_TO, as_type=MessageIds, all=True),
        [["a@example.com"], None],
    ),
}


@pytest.mark.parametrize("value", HEADER_VALUES)
def test_header_values_by_form(value: str) -> None:
    """
    Read a header's value as RFC 8621 (section 4.1.2) gives its form.

    One instance of a header the message hasn't is null whatever the form, and
    with :all there is a value for each instance, so none (4.1.3). Date,
    MessageIds and URLs are null for a header that doesn't parse; Addresses,
    GroupedAddresses, MessageIds and URLs are lists.
    """
    email = parse_email(
        {
            "id": "E1",
            "header:X-Absent:asRaw": None,
            "header:X-Absent:asText": None,
            "header:X-Absent:asRaw:all": [],
            "header:To:asAddresses": [
                {"name": "Bob", "email": "bob@example.com"},
                {"name": None, "email": "carol@example.com"},
            ],
            "header:Resent-To:asAddresses:all": [
                [{"name": "Bob", "email": "bob@example.com"}],
                [],
            ],
            "header:To:asGroupedAddresses": [
                {
                    "name": "Team",
                    "addresses": [{"name": "Bob", "email": "bob@example.com"}],
                },
                {
                    "name": None,
                    "addresses": [{"name": None, "email": "carol@example.com"}],
                },
            ],
            "header:Date:asDate": None,
            "header:List-Post:asURLs": ["mailto:list@example.com"],
            "header:List-Help:asURLs": None,
            "header:In-Reply-To:asMessageIds:all": [["a@example.com"], None],
        },
    )
    read, expected = HEADER_VALUES[value]
    assert read(email) == expected


def test_a_header_not_fetched_is_unset() -> None:
    email = parse_email({"id": "E1"})
    with pytest.raises(TypeError, match="unset"):
        _ = email.header(header="X-Not-Fetched")


def test_parse_an_email() -> None:
    email = parse_email(
        {
            "id": "E1",
            "blobId": "B1",
            "threadId": "T1",
            "mailboxIds": {"M1": True},
            "keywords": {"$seen": True},
            "size": 2048,
            "receivedAt": "2026-10-07T10:00:00Z",
            "headers": [{"name": "Subject", "value": " Hello"}],
            "messageId": ["m1@example.com"],
            "inReplyTo": None,
            "references": None,
            "sender": None,
            "from": [{"name": "Bob", "email": "bob@example.com"}],
            "to": [{"name": None, "email": "alice@example.com"}],
            "cc": None,
            "bcc": None,
            "replyTo": None,
            "subject": "Hello",
            "sentAt": "2026-10-07T12:00:00+02:00",
            "hasAttachment": False,
            "preview": "Hi Alice",
            "bodyValues": {
                "1": {
                    "value": "Hi Alice",
                    "isEncodingProblem": False,
                    "isTruncated": True,
                },
            },
            "textBody": [
                {
                    "partId": "1",
                    "blobId": "B1.1",
                    "size": 8,
                    "type": "text/plain",
                    "headers": [{"name": "Content-Type", "value": " text/plain"}],
                },
            ],
            "htmlBody": [],
            "attachments": [],
        },
    )
    assert (email.id, email.blob_id, email.thread_id, email.size) == (
        "E1",
        "B1",
        "T1",
        2048,
    )
    assert email.mailbox_ids == {"M1": True}
    assert email.keywords == {"$seen": True}
    assert email.received_at == dt.datetime(2026, 10, 7, 10, tzinfo=UTC)
    assert email.sent_at == dt.datetime(2026, 10, 7, 10, tzinfo=UTC)
    assert [(h.name, h.value) for h in email.headers] == [("Subject", " Hello")]
    assert email.message_id == ["m1@example.com"]
    assert email.in_reply_to is None
    assert email.from_ is not None
    assert [(a.name, a.email) for a in email.from_] == [("Bob", "bob@example.com")]
    assert email.to is not None
    assert email.to[0].name is None
    assert (email.subject, email.preview, email.has_attachment) == (
        "Hello",
        "Hi Alice",
        False,
    )
    value = email.body_values["1"]
    assert (value.value, value.is_encoding_problem, value.is_truncated) == (
        "Hi Alice",
        False,
        True,
    )
    (text,) = email.text_body
    assert (text.part_id, text.blob_id, text.size, text.type) == (
        "1",
        "B1.1",
        8,
        "text/plain",
    )
    assert (text.name, text.charset, text.disposition, text.cid) == (None,) * 4
    assert (text.language, text.location, text.sub_parts) == (None,) * 3
    assert [(h.name, h.value) for h in text.headers] == [
        ("Content-Type", " text/plain")
    ]


def test_body_structure_parses_at_every_depth() -> None:
    email = parse_email(
        {
            "id": "E1",
            "bodyStructure": {
                "type": "multipart/mixed",
                "size": 0,
                "subParts": [
                    {
                        "type": "multipart/alternative",
                        "size": 0,
                        "subParts": [
                            {
                                "type": "multipart/related",
                                "size": 0,
                                "subParts": [
                                    {"partId": "1", "type": "text/html", "size": 8},
                                ],
                            },
                        ],
                    },
                ],
            },
        },
    )
    root = email.body_structure
    assert root.sub_parts is not None
    (alternative,) = root.sub_parts
    assert alternative.type == "multipart/alternative"
    assert alternative.sub_parts is not None
    (related,) = alternative.sub_parts
    assert related.type == "multipart/related"
    assert related.sub_parts is not None
    (html,) = related.sub_parts
    assert (html.type, html.part_id, html.size) == ("text/html", "1", 8)
    assert html.sub_parts is None
