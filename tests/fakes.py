# Copyright (c) 2026 Nathan Zilora
# SPDX-License-Identifier: MIT

"""
A fake JMAP mail server for the scenario tests.

`FakeMailServer` keeps one account's mailboxes, emails, threads and blobs in
memory. `serve` runs it on 127.0.0.1, so jmapy's own session, request, upload
and download code sends it the requests this library builds, as it would to a
real server. It answers what the scenarios use (RFC 8620 and RFC 8621):
Mailbox/get, /query, /set and /changes; Email/import, /get, /query and /parse;
Thread/get; SearchSnippet/get; and result references between them. Like a real
server it wants basic auth on every endpoint, refuses a method whose capability
the request doesn't name in `using`, and rejects properties, filters and sorts
it doesn't know, so a misspelt property name fails a test.
"""

import asyncio
import datetime as dt
import email.utils
import html
import itertools
import re
from collections.abc import AsyncGenerator, Callable, Coroutine, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from email import message_from_bytes, policy
from email.headerregistry import Address, AddressHeader, Group, HeaderRegistry
from email.message import EmailMessage
from typing import Any, Literal, cast

from aiohttp import encode_basic_auth, web
from aiohttp.test_utils import TestServer
from jmapy.auth import BasicLogin
from jmapy.session import JMAPSession, start_session

from jmapy.capability.mail import MailCapability
from jmapy.capability.mail.email import Keywords

type JSON = dict[str, Any]
type SortKey = str | int | dt.datetime

ACCOUNT = "a1"
EMAIL = "alice@example.com"
PASSWORD = "hunter2"  # noqa: S105
CORE_URN = "urn:ietf:params:jmap:core"
MAIL_URN = MailCapability.URN

CORE_SETTINGS: JSON = {
    "maxSizeUpload": 50_000_000,
    "maxConcurrentUpload": 4,
    "maxSizeRequest": 10_000_000,
    "maxConcurrentRequests": 4,
    "maxCallsInRequest": 16,
    "maxObjectsInGet": 500,
    "maxObjectsInSet": 500,
    "collationAlgorithms": ["i;ascii-casemap"],
}

MAIL_ACCOUNT_SETTINGS: JSON = {
    "maxMailboxesPerEmail": None,
    "maxMailboxDepth": 10,
    "maxSizeMailboxName": 255,
    "maxSizeAttachmentsPerEmail": 50_000_000,
    "emailQuerySortOptions": ["receivedAt", "size", "subject"],
    "mayCreateTopLevelMailbox": True,
}
"""The mail capability's settings, which RFC 8621 puts in the account's."""

COUNTS = ["totalEmails", "unreadEmails", "totalThreads", "unreadThreads"]
"""The Mailbox properties that change when emails come and go."""

MAILBOX_PROPERTIES = frozenset(
    {
        "id",
        "name",
        "parentId",
        "role",
        "sortOrder",
        *COUNTS,
        "myRights",
        "isSubscribed",
    },
)

ALL_RIGHTS: JSON = dict.fromkeys(
    (
        "mayReadItems",
        "mayAddItems",
        "mayRemoveItems",
        "maySetSeen",
        "maySetKeywords",
        "mayCreateChild",
        "mayRename",
        "mayDelete",
        "maySubmit",
    ),
    True,
)

EMAIL_PROPERTIES = (
    "id",
    "blobId",
    "threadId",
    "mailboxIds",
    "keywords",
    "size",
    "receivedAt",
    "messageId",
    "inReplyTo",
    "references",
    "sender",
    "from",
    "to",
    "cc",
    "bcc",
    "replyTo",
    "subject",
    "sentAt",
    "hasAttachment",
    "preview",
    "bodyValues",
    "textBody",
    "htmlBody",
    "attachments",
)
"""What Email/get returns without `properties` (RFC 8621, section 4.2)."""

PARSE_PROPERTIES = (
    "messageId",
    "inReplyTo",
    "references",
    "sender",
    "from",
    "to",
    "cc",
    "bcc",
    "replyTo",
    "subject",
    "sentAt",
    "hasAttachment",
    "preview",
    "bodyValues",
    "textBody",
    "htmlBody",
    "attachments",
)
"""What Email/parse returns without `properties` (RFC 8621, section 4.9)."""

PARSE_METADATA = frozenset({"id", "threadId", "mailboxIds", "keywords", "receivedAt"})
"""What Email/parse answers null, for an email not in the store (4.9)."""

ADDRESS_HEADERS = {
    "sender": "Sender",
    "from": "From",
    "to": "To",
    "cc": "Cc",
    "bcc": "Bcc",
    "replyTo": "Reply-To",
}
ID_HEADERS = {
    "messageId": "Message-ID",
    "inReplyTo": "In-Reply-To",
    "references": "References",
}
SENT = dt.datetime(2026, 10, 7, 9, 30, tzinfo=dt.UTC)
"""When `message` says a message was sent, unless told otherwise."""

HEADER_FORMS = frozenset(
    {"Raw", "Text", "Addresses", "GroupedAddresses", "Date", "MessageIds", "URLs"}
)
"""The parsed forms of header properties the fake knows (RFC 8621, 4.1.2)."""


class MethodError(Exception):
    """A method call's error response (RFC 8620, section 3.6.2)."""

    def __init__(self, kind: str, description: str | None = None) -> None:
        super().__init__(kind)
        self.kind: str = kind
        self.description: str | None = description

    def response(self) -> JSON:
        answer: JSON = {"type": self.kind}
        if self.description is not None:
            answer["description"] = self.description
        return answer


def message(
    subject: str,
    *,
    sender: str = "Bob <bob@example.com>",
    to: str = f"Alice <{EMAIL}>",
    body: str = "Hello Alice",
    sent: dt.datetime = SENT,
    message_id: str | None = None,
    in_reply_to: str | None = None,
    html_body: str | None = None,
    attachment: bytes | None = None,
    attached: bytes | None = None,
) -> bytes:
    """Return an RFC 5322 message, as a mail client would upload it."""
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = to
    msg["Subject"] = subject
    msg["Date"] = email.utils.format_datetime(sent)
    msg["Message-ID"] = f"<{message_id or subject.replace(' ', '.')}@example.com>"
    if in_reply_to is not None:
        msg["In-Reply-To"] = f"<{in_reply_to}>"
        msg["References"] = f"<{in_reply_to}>"
    msg.set_content(body)
    if html_body is not None:
        msg.add_alternative(html_body, subtype="html")
    if attachment is not None:
        msg.add_attachment(
            attachment,
            maintype="application",
            subtype="pdf",
            filename="invoice.pdf",
        )
    if attached is not None:
        # A forwarded message, as a message/rfc822 part
        msg.add_attachment(message_from_bytes(attached, policy=policy.default))
    return msg.as_bytes(policy=policy.SMTP)


@dataclass
class Mailbox:
    name: str
    role: str | None = None
    sort_order: int = 0
    parent_id: str | None = None
    is_subscribed: bool = True


@dataclass
class Email:
    blob_id: str
    thread_id: str
    mailbox_ids: dict[str, bool]
    keywords: dict[str, bool]
    received_at: dt.datetime
    message: EmailMessage
    size: int

    @property
    def unread(self) -> bool:
        """Whether it has neither $seen nor $draft (RFC 8621, section 2)."""
        return not (
            self.keywords.get(Keywords.SEEN) or self.keywords.get(Keywords.DRAFT)
        )


@dataclass
class Change:
    """One change to an object of a type, logged for /changes."""

    state: int
    kind: Literal["created", "updated", "destroyed"]
    id: str
    counts_only: bool = False


@dataclass
class Part:
    """One body part of an email, numbered as Email/get reports it."""

    part: EmailMessage
    part_id: str | None
    sub_parts: list["Part"] = field(default_factory=list["Part"])


class FakeMailServer:
    """An in-memory JMAP mail server for one account, EMAIL's."""

    def __init__(self) -> None:
        self.mailboxes: dict[str, Mailbox] = {}
        self.emails: dict[str, Email] = {}
        self.blobs: dict[str, bytes] = {}
        self.states: dict[str, int] = {"Mailbox": 0, "Email": 0, "Thread": 0}
        self.log: dict[str, list[Change]] = {name: [] for name in self.states}
        self.api_requests: list[JSON] = []
        """Every API request body, as the server got it."""
        self._ids: itertools.count[int] = itertools.count(1)
        for name, role in (("Inbox", "inbox"), ("Sent", "sent"), ("Trash", "trash")):
            _ = self.add_mailbox(Mailbox(name, role, sort_order=len(self.mailboxes)))
        # A mailbox of the user's own, which hasAnyRole leaves out
        _ = self.add_mailbox(Mailbox("Receipts", sort_order=10))

    def new_id(self, prefix: str) -> str:
        return f"{prefix}{next(self._ids)}"

    def mailbox_id(self, name: str) -> str:
        return next(i for i, box in self.mailboxes.items() if box.name == name)

    def add_mailbox(self, mailbox: Mailbox) -> str:
        mailbox_id = self.new_id("M")
        self.mailboxes[mailbox_id] = mailbox
        self._changed("Mailbox", "created", mailbox_id)
        return mailbox_id

    def calls(self, method: str) -> list[JSON]:
        """Return the arguments of every call of `method` the server got."""
        return [
            args
            for request in self.api_requests
            for name, args, _ in cast(
                "list[tuple[str, JSON, str]]", request["methodCalls"]
            )
            if name == method
        ]

    def _changed(
        self,
        data_type: str,
        kind: Literal["created", "updated", "destroyed"],
        object_id: str,
        *,
        counts_only: bool = False,
    ) -> None:
        self.states[data_type] += 1
        change = Change(self.states[data_type], kind, object_id, counts_only)
        self.log[data_type].append(change)

    def app(self) -> web.Application:
        app = web.Application(middlewares=[self._auth])
        _ = app.router.add_get("/.well-known/jmap", self._session)
        _ = app.router.add_post("/api", self._api)
        _ = app.router.add_post("/upload/{account}/", self._upload)
        _ = app.router.add_get("/download/{account}/{blob}/{name}", self._download)
        return app

    @web.middleware
    async def _auth(
        self,
        request: web.Request,
        handler: Callable[[web.Request], Any],
    ) -> web.StreamResponse:
        if request.headers.get("Authorization") != encode_basic_auth(EMAIL, PASSWORD):
            return web.Response(status=401)
        return cast("web.StreamResponse", await handler(request))

    async def _session(self, request: web.Request) -> web.Response:
        base = str(request.url.origin())
        return web.json_response(
            {
                # The mail capability's session value is an empty object; its
                # settings are the account's (RFC 8621, section 1.3.1)
                "capabilities": {CORE_URN: CORE_SETTINGS, MAIL_URN: {}},
                "accounts": {
                    ACCOUNT: {
                        "name": EMAIL,
                        "isPersonal": True,
                        "isReadOnly": False,
                        "accountCapabilities": {
                            CORE_URN: {},
                            MAIL_URN: MAIL_ACCOUNT_SETTINGS,
                        },
                    },
                },
                "primaryAccounts": {CORE_URN: ACCOUNT, MAIL_URN: ACCOUNT},
                "username": EMAIL,
                "apiUrl": f"{base}/api",
                "downloadUrl": (
                    f"{base}/download/{{accountId}}/{{blobId}}/{{name}}?accept={{type}}"
                ),
                "uploadUrl": f"{base}/upload/{{accountId}}/",
                "eventSourceUrl": (
                    f"{base}/events?types={{types}}&closeafter={{closeafter}}"
                    "&ping={ping}"
                ),
                "state": "s1",
            },
        )

    async def _upload(self, request: web.Request) -> web.Response:
        if request.match_info["account"] != ACCOUNT:
            return web.Response(status=404)
        blob_id = self.new_id("B")
        self.blobs[blob_id] = await request.read()
        return web.json_response(
            {
                "accountId": ACCOUNT,
                "blobId": blob_id,
                "type": request.content_type,
                "size": len(self.blobs[blob_id]),
            },
        )

    async def _download(self, request: web.Request) -> web.Response:
        blob = self.blobs.get(request.match_info["blob"])
        if request.match_info["account"] != ACCOUNT or blob is None:
            return web.Response(status=404)
        return web.Response(body=blob, content_type="application/octet-stream")

    async def _api(self, request: web.Request) -> web.Response:
        body = cast("JSON", await request.json())
        self.api_requests.append(body)
        using = set(cast("list[str]", body["using"]))
        if unknown := using - {CORE_URN, MAIL_URN}:
            # The whole request is refused (RFC 8620, section 3.6.1)
            return web.json_response(
                {
                    "type": "urn:ietf:params:jmap:error:unknownCapability",
                    "status": 400,
                    "detail": f"Unknown capabilities: {', '.join(sorted(unknown))}",
                },
                status=400,
                content_type="application/problem+json",
            )
        responses: list[list[object]] = []
        for name, args, call_id in cast(
            "list[tuple[str, JSON, str]]",
            body["methodCalls"],
        ):
            try:
                responses.append(
                    [name, self._call(name, args, responses, using), call_id]
                )
            except MethodError as error:
                responses.append(["error", error.response(), call_id])
        return web.json_response(
            {"methodResponses": responses, "sessionState": "s1"},
        )

    def _call(
        self,
        name: str,
        args: JSON,
        responses: list[list[object]],
        using: set[str],
    ) -> JSON:
        methods: dict[str, Callable[[JSON], JSON]] = {
            "Mailbox/get": self._get_mailboxes,
            "Mailbox/query": self._query_mailboxes,
            "Mailbox/set": self._set_mailboxes,
            "Mailbox/changes": self._mailbox_changes,
            "Email/import": self._import_emails,
            "Email/get": self._get_emails,
            "Email/query": self._query_emails,
            "Email/parse": self._parse_emails,
            "Thread/get": self._get_threads,
            "SearchSnippet/get": self._search_snippets,
        }
        method = methods.get(name)
        # Without the mail capability in `using`, the server acts as if it had no
        # mail methods (RFC 8620, section 1.8)
        if method is None or MAIL_URN not in using:
            raise MethodError(kind="unknownMethod")
        resolved = _resolve(args, responses)
        if resolved.get("accountId") != ACCOUNT:
            raise MethodError(kind="accountNotFound")
        return {"accountId": ACCOUNT, **method(resolved)}

    # Mailboxes

    def _mailbox_json(self, mailbox_id: str) -> JSON:
        box = self.mailboxes[mailbox_id]
        inside = [e for e in self.emails.values() if mailbox_id in e.mailbox_ids]
        return {
            "id": mailbox_id,
            "name": box.name,
            "parentId": box.parent_id,
            "role": box.role,
            "sortOrder": box.sort_order,
            "totalEmails": len(inside),
            "unreadEmails": sum(e.unread for e in inside),
            "totalThreads": len({e.thread_id for e in inside}),
            "unreadThreads": len({e.thread_id for e in inside if e.unread}),
            "myRights": ALL_RIGHTS,
            "isSubscribed": box.is_subscribed,
        }

    def _get_mailboxes(self, args: JSON) -> JSON:
        return _get(
            {i: self._mailbox_json(i) for i in self.mailboxes},
            args,
            state=self.states["Mailbox"],
            known=MAILBOX_PROPERTIES,
        )

    def _query_mailboxes(self, args: JSON) -> JSON:
        # sortAsTree and filterAsTree change nothing here: every mailbox the
        # scenarios make is top-level
        def matches(item: tuple[str, Mailbox], condition: JSON) -> bool:
            mailbox = item[1]
            match condition:
                case {"hasAnyRole": bool(has)}:
                    return (mailbox.role is not None) == has
                case {"name": str(name)}:
                    return name.lower() in mailbox.name.lower()
                case _:
                    raise MethodError(
                        kind="unsupportedFilter", description=str(condition)
                    )

        def key(item: tuple[str, Mailbox], prop: str) -> SortKey:
            match prop:
                case "name":
                    return item[1].name
                case "sortOrder":
                    return item[1].sort_order
                case _:
                    raise MethodError(kind="unsupportedSort", description=prop)

        found = _filtered(
            self.mailboxes.items(),
            cast("JSON | None", args.get("filter")),
            matches,
        )
        found = _sorted(found, cast("list[JSON]", args.get("sort", [])), key)
        return _query_result([i for i, _ in found], args, self.states["Mailbox"])

    def _set_mailboxes(self, args: JSON) -> JSON:
        old_state = self.states["Mailbox"]
        if args.get("ifInState", str(old_state)) != str(old_state):
            raise MethodError(kind="stateMismatch")
        created: JSON = {}
        creations = cast("dict[str, JSON]", args.get("create") or {})
        for creation_id, props in creations.items():
            if "name" not in props:
                raise MethodError(kind="invalidProperties", description="name")
            mailbox = Mailbox(name="")
            _patch_mailbox(mailbox, props)
            created[creation_id] = {"id": self.add_mailbox(mailbox)}
        updated: JSON = {}
        not_updated: JSON = {}
        patches = cast("dict[str, JSON]", args.get("update") or {})
        for mailbox_id, patch in patches.items():
            if mailbox_id not in self.mailboxes:
                not_updated[mailbox_id] = {"type": "notFound"}
                continue
            _patch_mailbox(self.mailboxes[mailbox_id], patch)
            self._changed("Mailbox", "updated", mailbox_id)
            updated[mailbox_id] = None
        destroyed: list[str] = []
        not_destroyed: JSON = {}
        remove_emails = cast("bool", args.get("onDestroyRemoveEmails", False))
        for mailbox_id in cast("list[str]", args.get("destroy") or []):
            error = self._destroy_mailbox(mailbox_id, remove_emails=remove_emails)
            if error is None:
                destroyed.append(mailbox_id)
            else:
                not_destroyed[mailbox_id] = {"type": error}
        return {
            "oldState": str(old_state),
            "newState": str(self.states["Mailbox"]),
            "created": created or None,
            "updated": updated or None,
            "destroyed": destroyed or None,
            "notCreated": None,
            "notUpdated": not_updated or None,
            "notDestroyed": not_destroyed or None,
        }

    def _destroy_mailbox(self, mailbox_id: str, *, remove_emails: bool) -> str | None:
        """Destroy a mailbox; return why not if it can't be (RFC 8621, 2.5)."""
        if mailbox_id not in self.mailboxes:
            return "notFound"
        inside = [i for i, e in self.emails.items() if mailbox_id in e.mailbox_ids]
        if inside and not remove_emails:
            return "mailboxHasEmail"
        for email_id in inside:
            stored = self.emails[email_id]
            del stored.mailbox_ids[mailbox_id]
            if stored.mailbox_ids:
                self._changed("Email", "updated", email_id)
            else:
                # In no other mailbox, so gone with this one
                del self.emails[email_id]
                self._changed("Email", "destroyed", email_id)
                self._changed("Thread", "updated", stored.thread_id)
        del self.mailboxes[mailbox_id]
        self._changed("Mailbox", "destroyed", mailbox_id)
        return None

    def _mailbox_changes(self, args: JSON) -> JSON:
        since = int(cast("str", args["sinceState"]))
        entries = [c for c in self.log["Mailbox"] if c.state > since]
        created = {c.id for c in entries if c.kind == "created"}
        destroyed = {c.id for c in entries if c.kind == "destroyed"}
        # Made and gone again since: nothing the client needs to hear of
        gone = created & destroyed
        created -= gone
        destroyed -= gone
        updates = [
            c
            for c in entries
            if c.kind == "updated" and c.id not in created | destroyed | gone
        ]
        return {
            "oldState": str(since),
            "newState": str(self.states["Mailbox"]),
            "hasMoreChanges": False,
            "created": sorted(created),
            "updated": sorted({c.id for c in updates}),
            "destroyed": sorted(destroyed),
            # Only the counts, as far as the server can tell (RFC 8621, 2.2)
            "updatedProperties": (
                COUNTS if updates and all(c.counts_only for c in updates) else None
            ),
        }

    # Emails

    def _import_emails(self, args: JSON) -> JSON:
        old_state = self.states["Email"]
        created: JSON = {}
        not_created: JSON = {}
        for creation_id, props in cast("dict[str, JSON]", args["emails"]).items():
            try:
                email_id = self._import_email(props)
            except MethodError as error:
                not_created[creation_id] = error.response()
                continue
            stored = self.emails[email_id]
            created[creation_id] = {
                "id": email_id,
                "blobId": stored.blob_id,
                "threadId": stored.thread_id,
                "size": stored.size,
            }
        return {
            "oldState": str(old_state),
            "newState": str(self.states["Email"]),
            "created": created or None,
            "notCreated": not_created or None,
        }

    def _import_email(self, props: JSON) -> str:
        blob_id = cast("str", props["blobId"])
        if blob_id not in self.blobs:
            raise MethodError(kind="blobNotFound")
        mailbox_ids = cast("dict[str, bool]", props["mailboxIds"])
        if not mailbox_ids or not set(mailbox_ids) <= set(self.mailboxes):
            raise MethodError(kind="invalidProperties", description="mailboxIds")
        received_at = cast("str | None", props.get("receivedAt"))
        parsed = message_from_bytes(self.blobs[blob_id], policy=policy.default)
        email_id = self.new_id("E")
        thread_id = self._thread_of(parsed) or self.new_id("T")
        self._changed(
            "Thread",
            "updated" if self._thread_emails(thread_id) else "created",
            thread_id,
        )
        self.emails[email_id] = Email(
            blob_id=blob_id,
            thread_id=thread_id,
            mailbox_ids=dict(mailbox_ids),
            keywords=dict(cast("dict[str, bool]", props.get("keywords") or {})),
            received_at=(
                dt.datetime.now(dt.UTC)
                if received_at is None
                else _parse_utc_date(received_at)
            ),
            message=parsed,
            size=len(self.blobs[blob_id]),
        )
        self._changed("Email", "created", email_id)
        for mailbox_id in mailbox_ids:
            self._changed("Mailbox", "updated", mailbox_id, counts_only=True)
        return email_id

    def _thread_of(self, parsed: EmailMessage) -> str | None:
        """Return the thread of the emails `parsed` replies to, if any are here."""
        replied = {
            *(_message_ids(parsed, "In-Reply-To") or []),
            *(_message_ids(parsed, "References") or []),
        }
        return next(
            (
                e.thread_id
                for e in self.emails.values()
                if replied & set(_message_ids(e.message, "Message-ID") or [])
            ),
            None,
        )

    def _thread_emails(self, thread_id: str) -> list[str]:
        return sorted(
            (i for i, e in self.emails.items() if e.thread_id == thread_id),
            key=lambda i: self.emails[i].received_at,
        )

    def _get_emails(self, args: JSON) -> JSON:
        wanted = _wanted_email_properties(args, EMAIL_PROPERTIES)
        ids = cast("list[str] | None", args.get("ids"))
        found = {
            email_id: {
                "id": email_id,
                **{
                    p: self._email_property(email_id, self.emails[email_id], p, args)
                    for p in wanted
                },
            }
            for email_id in (self.emails if ids is None else ids)
            if email_id in self.emails
        }
        return {
            "state": str(self.states["Email"]),
            "list": list(found.values()),
            "notFound": [i for i in ids or [] if i not in found],
        }

    def _parse_emails(self, args: JSON) -> JSON:
        wanted = _wanted_email_properties(args, PARSE_PROPERTIES)
        parsed: JSON = {}
        not_parsable: list[str] = []
        not_found: list[str] = []
        for blob_id in cast("list[str]", args["blobIds"]):
            data = self.blobs.get(blob_id)
            if data is None:
                not_found.append(blob_id)
                continue
            msg = message_from_bytes(data, policy=policy.default)
            if not msg.keys():
                # No header fields: not a message
                not_parsable.append(blob_id)
                continue
            # Read as an email that isn't in the store, and has no metadata
            unstored = Email(
                blob_id=blob_id,
                thread_id="",
                mailbox_ids={},
                keywords={},
                received_at=SENT,
                message=msg,
                size=len(data),
            )
            parsed[blob_id] = {
                p: (
                    None
                    if p in PARSE_METADATA
                    else self._email_property(blob_id, unstored, p, args)
                )
                for p in wanted
            }
        # Each null if there are none (RFC 8621, section 4.9)
        return {
            "parsed": parsed or None,
            "notParsable": not_parsable or None,
            "notFound": not_found or None,
        }

    def _email_property(  # noqa: C901, PLR0911, PLR0912
        self,
        email_id: str,
        stored: Email,
        prop: str,
        args: JSON,
    ) -> object:
        msg = stored.message
        parts = _number_parts(msg)
        match prop:
            case "id":
                return email_id
            case "blobId":
                return stored.blob_id
            case "threadId":
                return stored.thread_id
            case "mailboxIds":
                return stored.mailbox_ids
            case "keywords":
                return stored.keywords
            case "size":
                return stored.size
            case "receivedAt":
                return _utc_date(stored.received_at)
            case "subject":
                return _text(msg, "Subject")
            case "sentAt":
                return _header_form(msg, "Date", "Date")
            case "preview":
                return _body_text(msg)[:256]
            case "hasAttachment":
                return bool(_leaves(parts, "attachment"))
            case "bodyStructure":
                return self._part_json(stored, parts)
            case "textBody" | "htmlBody" | "attachments":
                kind = {"textBody": "plain", "htmlBody": "html"}.get(prop, "attachment")
                return [self._part_json(stored, p) for p in _leaves(parts, kind)]
            case "bodyValues":
                return _body_values(parts, args)
            case _ if prop in ADDRESS_HEADERS:
                return _addresses(msg, ADDRESS_HEADERS[prop])
            case _ if prop in ID_HEADERS:
                return _message_ids(msg, ID_HEADERS[prop])
            case _:
                return _header_property(msg, prop)

    def _part_json(self, stored: Email, part: Part) -> JSON:
        content = part.part
        answer: JSON = {
            "partId": part.part_id,
            "type": content.get_content_type(),
            "charset": content.get_content_charset(),
            "disposition": content.get_content_disposition(),
            "name": content.get_filename(),
        }
        if part.part_id is None:
            answer["subParts"] = [self._part_json(stored, p) for p in part.sub_parts]
            answer["blobId"] = None
            answer["size"] = 0
        else:
            if content.get_content_type() == "message/rfc822":
                # The attached message, which Email/parse can read
                (attached,) = cast("list[EmailMessage]", content.get_payload())
                data = attached.as_bytes(policy=policy.SMTP)
            else:
                data = cast("bytes", content.get_payload(decode=True))
            # Each part's content is a blob of its own
            blob_id = f"{stored.blob_id}.{part.part_id}"
            self.blobs[blob_id] = data
            answer["blobId"] = blob_id
            answer["size"] = len(data)
        return answer

    def _query_emails(self, args: JSON) -> JSON:
        def key(item: tuple[str, Email], prop: str) -> SortKey:
            stored = item[1]
            match prop:
                case "receivedAt":
                    return stored.received_at
                case "size":
                    return stored.size
                case "subject":
                    return (_text(stored.message, "Subject") or "").lower()
                case _:
                    raise MethodError(kind="unsupportedSort", description=prop)

        found = _filtered(
            self.emails.items(),
            cast("JSON | None", args.get("filter")),
            lambda item, condition: _email_matches(item[1], condition),
        )
        found = _sorted(found, cast("list[JSON]", args.get("sort", [])), key)
        if args.get("collapseThreads"):
            # Only the first email of each thread
            firsts: dict[str, tuple[str, Email]] = {}
            for email_id, stored in found:
                _ = firsts.setdefault(stored.thread_id, (email_id, stored))
            found = list(firsts.values())
        return _query_result([i for i, _ in found], args, self.states["Email"])

    def _get_threads(self, args: JSON) -> JSON:
        threads = {e.thread_id for e in self.emails.values()}
        return _get(
            {t: {"id": t, "emailIds": self._thread_emails(t)} for t in threads},
            args,
            state=self.states["Thread"],
            known=frozenset({"id", "emailIds"}),
        )

    def _search_snippets(self, args: JSON) -> JSON:
        terms = _search_terms(cast("JSON | None", args.get("filter")))
        snippets: list[JSON] = []
        not_found: list[str] = []
        for email_id in cast("list[str]", args["emailIds"]):
            stored = self.emails.get(email_id)
            if stored is None:
                not_found.append(email_id)
                continue
            snippets.append(
                {
                    "emailId": email_id,
                    "subject": _mark(_text(stored.message, "Subject") or "", terms),
                    "preview": _mark(_body_text(stored.message), terms),
                },
            )
        # Null when every email was found (RFC 8621, section 5.1)
        return {"list": snippets, "notFound": not_found or None}


@asynccontextmanager
async def serve(server: FakeMailServer) -> AsyncGenerator[str]:
    """Run `server` on 127.0.0.1 and give the URL of its session resource."""
    async with TestServer(server.app(), host="127.0.0.1") as http:
        yield str(http.make_url("/.well-known/jmap"))


@asynccontextmanager
async def connected(server: FakeMailServer) -> AsyncGenerator[JMAPSession]:
    """Start a mail session on `server` and enter it, as an application would."""
    async with (
        serve(server) as endpoint,
        start_session(
            BasicLogin(EMAIL, PASSWORD),
            MailCapability,
            jmap_session_endpoint=endpoint,
        ) as session,
    ):
        yield session


def run(
    server: FakeMailServer,
    scenario: Callable[[JMAPSession], Coroutine[Any, Any, None]],
) -> None:
    """Run `scenario` in a mail session on `server`, served for the while."""

    async def main() -> None:
        async with connected(server) as session:
            await scenario(session)

    asyncio.run(main())


def _resolve(args: JSON, responses: list[list[object]]) -> JSON:
    """Replace result references ("#ids": {"resultOf": ...}) with their values."""
    resolved: JSON = {}
    for key, value in args.items():  # pyright: ignore[reportAny]
        if not key.startswith("#"):
            resolved[key] = value
            continue
        reference = cast("dict[str, str]", value)
        result = next(
            (
                response
                for name, response, call_id in responses
                if call_id == reference["resultOf"] and name == reference["name"]
            ),
            None,
        )
        if result is None:
            raise MethodError(kind="invalidResultReference")
        resolved[key[1:]] = _pointer(result, reference["path"].split("/")[1:])
    return resolved


def _pointer(value: object, parts: list[str]) -> object:
    """Evaluate a JSON pointer, where * maps over a list (RFC 8620, 3.7)."""
    if not parts:
        return value
    head, *rest = parts
    head = head.replace("~1", "/").replace("~0", "~")
    if head == "*":
        items = [_pointer(item, rest) for item in cast("list[object]", value)]
        # A list from each item is flattened into one
        return [
            leaf
            for item in items
            for leaf in (
                cast("list[object]", item) if isinstance(item, list) else [item]
            )
        ]
    if isinstance(value, list):
        return _pointer(cast("list[object]", value)[int(head)], rest)
    return _pointer(cast("dict[str, object]", value)[head], rest)


def _get(
    found: dict[str, JSON],
    args: JSON,
    *,
    state: int,
    known: frozenset[str],
) -> JSON:
    """Answer a /get of `found`, by `ids` (all without) and `properties`."""
    ids = cast("list[str] | None", args.get("ids"))
    properties = cast("list[str] | None", args.get("properties"))
    if properties is not None and (unknown := set(properties) - known):
        raise MethodError(
            kind="invalidArguments",
            description=f"Unknown properties: {sorted(unknown)}",
        )
    picked = [found[i] for i in (found if ids is None else ids) if i in found]
    return {
        "state": str(state),
        "list": [
            obj
            if properties is None
            else {k: v for k, v in obj.items() if k in {*properties, "id"}}  # pyright: ignore[reportAny]
            for obj in picked
        ],
        "notFound": [i for i in ids or [] if i not in found],
    }


def _filtered[T](
    items: Iterable[T],
    query: JSON | None,
    matches: Callable[[T, JSON], bool],
) -> list[T]:
    """Keep the items `query`, a FilterCondition or a FilterOperator, matches."""

    def check(item: T, condition: JSON) -> bool:
        if "operator" not in condition:
            return matches(item, condition)
        results = [check(item, c) for c in cast("list[JSON]", condition["conditions"])]
        match cast("str", condition["operator"]):
            case "AND":
                return all(results)
            case "OR":
                return any(results)
            case _:
                return not any(results)

    return [item for item in items if query is None or check(item, query)]


def _sorted[T](
    items: list[T],
    comparators: list[JSON],
    key: Callable[[T, str], SortKey],
) -> list[T]:
    """Sort by each comparator in turn, the first deciding (RFC 8620, 5.5)."""
    for comparator in reversed(comparators):
        prop = cast("str", comparator["property"])
        items = sorted(
            items,
            key=lambda item, prop=prop: key(item, prop),
            reverse=not comparator.get("isAscending", True),
        )
    return items


def _query_result(ids: list[str], args: JSON, state: int) -> JSON:
    position = cast("int", args.get("position", 0))
    limit = cast("int | None", args.get("limit"))
    window = ids[position:] if limit is None else ids[position : position + limit]
    answer: JSON = {
        "queryState": str(state),
        "canCalculateChanges": False,
        "position": position,
        "ids": window,
    }
    if args.get("calculateTotal"):
        answer["total"] = len(ids)
    if limit is not None:
        answer["limit"] = limit
    return answer


def _patch_mailbox(mailbox: Mailbox, props: JSON) -> None:
    """Set Mailbox properties on the fake's mailbox, refusing those it hasn't."""
    names = {
        "name": "name",
        "role": "role",
        "sortOrder": "sort_order",
        "parentId": "parent_id",
        "isSubscribed": "is_subscribed",
    }
    if unknown := set(props) - set(names):
        raise MethodError(
            kind="invalidProperties", description=", ".join(sorted(unknown))
        )
    for prop, value in cast("dict[str, object]", props).items():
        setattr(mailbox, names[prop], value)


def _wanted_email_properties(args: JSON, default: Iterable[str]) -> list[str]:
    """Return the properties an Email/get or /parse asks for, refusing unknown ones."""
    properties = cast("list[str] | None", args.get("properties"))
    wanted = list(default if properties is None else properties)
    if unknown := [p for p in wanted if not _known_email_property(p)]:
        raise MethodError(
            kind="invalidArguments", description=f"Unknown properties: {unknown}"
        )
    return wanted


def _known_email_property(prop: str) -> bool:
    if prop in EMAIL_PROPERTIES or prop == "bodyStructure":
        return True
    match prop.split(":"):
        case ["header", str(), *rest] if len(rest) <= 2:
            form, *all_ = rest or ["asRaw"]
            if form == "all":
                form, all_ = "asRaw", ["all"]
            return form.removeprefix("as") in HEADER_FORMS and all_ in ([], ["all"])
        case _:
            return False


def _email_matches(stored: Email, condition: JSON) -> bool:  # noqa: C901, PLR0911, PLR0912
    msg = stored.message
    if "inMailboxOtherThan" in condition:
        others = cast("list[str]", condition["inMailboxOtherThan"])
        return bool(set(stored.mailbox_ids) - set(others))
    match condition:
        case {"inMailbox": str(mailbox_id)}:
            return mailbox_id in stored.mailbox_ids
        case {"before": str(moment)}:
            return stored.received_at < _parse_utc_date(moment)
        case {"after": str(moment)}:
            return stored.received_at >= _parse_utc_date(moment)
        case {"minSize": int(size)}:
            return stored.size >= size
        case {"maxSize": int(size)}:
            return stored.size < size
        case {"hasKeyword": str(keyword)}:
            return stored.keywords.get(keyword, False)
        case {"notKeyword": str(keyword)}:
            return not stored.keywords.get(keyword, False)
        case {"text": str(text)}:
            searched = (
                _text(msg, "Subject") or "",
                _text(msg, "From") or "",
                _text(msg, "To") or "",
                _body_text(msg),
            )
            return any(text.lower() in s.lower() for s in searched)
        case {"body": str(text)}:
            return text.lower() in _body_text(msg).lower()
        case {"header": [str(name)]}:
            return name in msg
        case {"header": [str(name), str(text)]}:
            values = cast("list[object]", msg.get_all(name, []))
            return any(text.lower() in str(v).lower() for v in values)
        case _:
            raise MethodError(kind="unsupportedFilter", description=str(condition))


def _parse_utc_date(text: str) -> dt.datetime:
    """Read a UTCDate, which must be in UTC, written Z (RFC 8620, 1.4)."""
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z", text):
        raise MethodError(kind="invalidArguments", description=f"Not a UTCDate: {text}")
    return dt.datetime.fromisoformat(text)


def _utc_date(moment: dt.datetime) -> str:
    return moment.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _search_terms(query: JSON | None) -> list[str]:
    """Return what `query` searches the text for, to mark in snippets."""
    if query is None:
        return []
    if "operator" in query:
        return [
            term
            for c in cast("list[JSON]", query["conditions"])
            for term in _search_terms(c)
        ]
    return [cast("str", v) for k, v in query.items() if k in {"text", "body"}]  # pyright: ignore[reportAny]


def _mark(text: str, terms: list[str]) -> str | None:
    """Return `text` as HTML with each term in <mark>, or None if none is there."""
    if not any(t.lower() in text.lower() for t in terms):
        return None
    pattern = "|".join(re.escape(t) for t in terms)
    pieces = re.split(f"({pattern})", text, flags=re.IGNORECASE)
    # re.split puts the matches at the odd indexes
    return "".join(
        f"<mark>{html.escape(piece)}</mark>" if index % 2 else html.escape(piece)
        for index, piece in enumerate(pieces)
    )


def _text(msg: EmailMessage, name: str) -> str | None:
    value = cast("object", msg[name])
    return None if value is None else str(value)


def _addresses(msg: EmailMessage, name: str) -> list[JSON] | None:
    values = [str(v) for v in cast("list[object]", msg.get_all(name, []))]
    if not values:
        return None
    return [
        {"name": display or None, "email": address}
        for display, address in email.utils.getaddresses(values)
    ]


def _message_ids(msg: EmailMessage, name: str) -> list[str] | None:
    value = _text(msg, name)
    return None if value is None else re.findall(r"<([^>]+)>", value)


def _header_form(msg: EmailMessage, name: str, form: str) -> object:
    """
    Return the last `name` header in `form`, or None without one.

    RFC 8621, section 4.1.3.
    """
    values = _header_forms(msg, name, form)
    return values[-1] if values else None


def _header_forms(msg: EmailMessage, name: str, form: str) -> list[object]:
    """Return every `name` header in `form`, in order (RFC 8621, 4.1.2)."""
    raw = [
        value
        for key, value in cast("list[tuple[str, str]]", list(msg.raw_items()))
        if key.lower() == name.lower()
    ]
    parsed = [str(v) for v in cast("list[object]", msg.get_all(name, []))]
    match form:
        case "Raw":
            # Everything after the colon, its leading space included
            return [f" {value}" for value in raw]
        case "Text":
            return list(parsed)
        case "Addresses":
            return [
                [_address(a) for g in _address_groups(value) for a in g.addresses]
                for value in parsed
            ]
        case "GroupedAddresses":
            return [
                [
                    {
                        "name": g.display_name,
                        "addresses": [_address(a) for a in g.addresses],
                    }
                    for g in _address_groups(value)
                ]
                for value in parsed
            ]
        case "Date":
            return [_date_form(value) for value in parsed]
        case _:  # MessageIds and URLs: what is in <...>, or null for nothing
            return [re.findall(r"<([^>]+)>", value) or None for value in parsed]


ADDRESS_LIST = HeaderRegistry()
"""Parses a header's value as an address-list, whatever the header's name."""


def _address_groups(value: str) -> tuple[Group, ...]:
    """Parse a header's value as an address-list (RFC 8621, 4.1.2.3 and 4.1.2.4)."""
    header = cast("AddressHeader", cast("object", ADDRESS_LIST("To", value)))
    return header.groups


def _address(address: Address) -> JSON:
    """Return `address` as an EmailAddress (RFC 8621, 4.1.2.3)."""
    return {"name": address.display_name or None, "email": address.addr_spec}


def _date_form(value: str) -> str | None:
    """Return the Date form of a header (RFC 8621, 4.1.2.6): null if unparsable."""
    try:
        return email.utils.parsedate_to_datetime(value).isoformat()
    except ValueError:
        return None


def _header_property(msg: EmailMessage, prop: str) -> object:
    """Answer a header:{name}[:as{form}][:all] property."""
    _, name, *rest = prop.split(":")
    every = bool(rest) and rest[-1] == "all"
    forms = [part for part in rest if part != "all"]
    form = forms[0].removeprefix("as") if forms else "Raw"
    if every:
        return _header_forms(msg, name, form)
    return _header_form(msg, name, form)


def _number_parts(msg: EmailMessage) -> Part:
    """Give the leaf parts partIds 1, 2, ... in order, and multiparts none."""
    counter = itertools.count(1)

    def number(part: EmailMessage) -> Part:
        # Only a multipart/* has sub-parts: an attached message/rfc822 is a leaf
        # (RFC 8621, section 4.1.4)
        if part.get_content_maintype() == "multipart":
            children = cast("list[EmailMessage]", part.get_payload())
            return Part(part, None, [number(child) for child in children])
        return Part(part, str(next(counter)))

    return number(msg)


def _leaves(root: Part, kind: str) -> list[Part]:
    """Return the attachments, or the inline text/{kind} parts."""
    if root.part_id is None:
        return [leaf for child in root.sub_parts for leaf in _leaves(child, kind)]
    attached = root.part.get_content_disposition() == "attachment"
    if kind == "attachment":
        return [root] if attached else []
    inline = not attached and root.part.get_content_type() == f"text/{kind}"
    return [root] if inline else []


def _body_values(parts: Part, args: JSON) -> JSON:
    """Return the values of the text parts Email/get's arguments ask for."""
    kinds = [
        kind
        for kind, flag in (
            ("plain", "fetchTextBodyValues"),
            ("html", "fetchHTMLBodyValues"),
        )
        if args.get(flag) or args.get("fetchAllBodyValues")
    ]
    return {
        cast("str", part.part_id): {
            # Decoded, with each CRLF made LF (RFC 8621, section 4.1.4)
            "value": cast("str", part.part.get_content()).replace("\r\n", "\n"),
            "isEncodingProblem": False,
            "isTruncated": False,
        }
        for kind in kinds
        for part in _leaves(parts, kind)
    }


def _body_text(msg: EmailMessage) -> str:
    texts = _leaves(_number_parts(msg), "plain")
    return " ".join(cast("str", p.part.get_content()).strip() for p in texts)
