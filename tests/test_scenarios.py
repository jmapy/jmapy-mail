# Copyright (c) 2026 Nathan Zilora
# SPDX-License-Identifier: MIT

"""
Mail scenarios, run through jmapy against the fake mail server.

Each starts a session the way an application does, so the requests this
library builds go over HTTP and their answers come back through its models.
"""

import datetime as dt
from collections.abc import Callable

import pytest
from jmapy.orm import and_
from jmapy.orm.base import AnyChain
from jmapy.orm.filtering import Comparator
from jmapy.session import JMAPSession

from jmapy.capability.mail import Email, EmailImport, Mailbox, SearchSnippet, Thread
from jmapy.capability.mail.email import (
    Addresses,
    Date,
    GroupedAddresses,
    Header,
    Keywords,
    Text,
)
from tests.fakes import CORE_URN, COUNTS, MAIL_URN, FakeMailServer, message, run

JUNE = dt.datetime(2026, 6, 1, tzinfo=dt.UTC)
HOUR = dt.timedelta(hours=1)


async def import_message(
    session: JMAPSession,
    server: FakeMailServer,
    data: bytes,
    *,
    mailbox: str = "Inbox",
    keywords: dict[str, bool] | None = None,
    received_at: dt.datetime | None = None,
) -> str:
    """Upload `data` and import it into `mailbox`; return the new email's id."""
    blob = await session.upload(data, content_type="message/rfc822")
    assert blob.blob_id is not None
    props = EmailImport(
        blob_id=blob.blob_id,
        mailbox_ids={server.mailbox_id(mailbox): True},
        keywords=keywords or {},
    )
    if received_at is not None:
        props.received_at = received_at
    imported = await session.execute(Email.import_({"new": props}))
    created = imported.expect_first().created
    assert created is not None
    return created["new"].id


def test_find_the_mailboxes_that_have_a_role(server: FakeMailServer) -> None:
    async def scenario(session: JMAPSession) -> None:
        response = await session.execute(
            Mailbox.query(
                filter=Mailbox.has_any_role(has=True),
                sort=[Mailbox.sort_order],
            ).then(lambda found: Mailbox.get(ids=found.ids)),
        )
        query, got = response.expect_all()
        assert [box.name for box in got.list] == ["Inbox", "Sent", "Trash"]
        assert [box.role for box in got.list] == ["inbox", "sent", "trash"]
        assert query.ids == [box.id for box in got.list]
        inbox = got.list[0]
        assert inbox.parent_id is None
        assert inbox.total_emails == 0
        assert inbox.my_rights.may_rename
        assert inbox.is_subscribed

    run(server, scenario)
    # The get took the query's ids as a result reference
    (get,) = server.calls("Mailbox/get")
    assert get["#ids"]["path"] == "/ids"


def test_import_a_message_and_read_it_back(server: FakeMailServer) -> None:
    sent = dt.datetime(2026, 5, 31, 22, 15, tzinfo=dt.UTC)
    data = message("Quarterly report", sent=sent, message_id="report.1")

    async def scenario(session: JMAPSession) -> None:
        email_id = await import_message(
            session,
            server,
            data,
            keywords={Keywords.SEEN: True},
            received_at=JUNE,
        )
        response = await session.execute(
            Email.get(
                ids=[email_id],
                properties=[
                    Email.subject,
                    Email.from_,
                    Email.to,
                    Email.message_id,
                    Email.received_at,
                    Email.keywords,
                    Email.mailbox_ids,
                    Email.blob_id,
                    Email.header(header=Header.DATE, as_type=Date),
                    Email.header(header=Header.SUBJECT, as_type=Text),
                ],
            ),
        )
        (email,) = response.expect_first().list
        assert email.subject == "Quarterly report"
        assert email.from_ is not None
        assert [(a.name, a.email) for a in email.from_] == [("Bob", "bob@example.com")]
        assert email.to is not None
        assert [a.email for a in email.to] == ["alice@example.com"]
        assert email.message_id == ["report.1@example.com"]
        assert email.received_at == JUNE
        assert email.keywords == {Keywords.SEEN: True}
        assert email.mailbox_ids == {server.mailbox_id("Inbox"): True}
        assert email.header(header=Header.DATE, as_type=Date) == sent
        assert email.header(header=Header.SUBJECT, as_type=Text) == "Quarterly report"
        # The message comes back byte for byte
        assert b"".join([chunk async for chunk in session.download(email)]) == data

    run(server, scenario)
    (imported,) = server.calls("Email/import")
    assert imported["emails"]["new"]["receivedAt"] == "2026-06-01T00:00:00Z"


def test_an_import_of_a_missing_blob_is_refused(server: FakeMailServer) -> None:
    async def scenario(session: JMAPSession) -> None:
        props = EmailImport(
            blob_id="Bnothing",
            mailbox_ids={server.mailbox_id("Inbox"): True},
        )
        response = await session.execute(Email.import_({"lost": props}))
        answer = response.expect_first()
        assert answer.created is None
        assert answer.not_created is not None
        assert answer.not_created["lost"].type == "blobNotFound"
        assert answer.old_state == answer.new_state

    run(server, scenario)


def test_query_a_mailbox_by_date(server: FakeMailServer) -> None:
    async def scenario(session: JMAPSession) -> None:
        days = [
            await import_message(
                session,
                server,
                message(f"Day {day}"),
                received_at=JUNE + day * 24 * HOUR,
            )
            for day in range(3)
        ]
        _ = await import_message(
            session,
            server,
            message("Filed away"),
            mailbox="Receipts",
            received_at=JUNE + 24 * HOUR,
        )
        inbox = server.mailbox_id("Inbox")
        newest_first = await session.execute(
            Email.query(
                filter=and_(Email.in_mailbox(inbox), Email.after(JUNE + 24 * HOUR)),
                sort=[Comparator("receivedAt", is_ascending=False)],
                calculate_total=True,
            ),
        )
        found = newest_first.expect_first()
        assert found.ids == [days[2], days[1]]
        assert found.total == 2
        before = await session.execute(
            Email.query(
                filter=Email.before(JUNE + 24 * HOUR), sort=[Email.received_at]
            ),
        )
        assert before.expect_first().ids == [days[0]]

    run(server, scenario)
    # The dates went out as UTCDates
    after, before = server.calls("Email/query")
    assert after["filter"]["conditions"][1] == {"after": "2026-06-02T00:00:00Z"}
    assert before["filter"] == {"before": "2026-06-02T00:00:00Z"}


def test_read_the_parts_of_a_message(server: FakeMailServer) -> None:
    pdf = b"%PDF-1.7 not really"
    data = message(
        "Invoice 7",
        body="Please find the invoice attached.",
        html_body="<p>Please find the invoice attached.</p>",
        attachment=pdf,
    )

    async def scenario(session: JMAPSession) -> None:
        email_id = await import_message(session, server, data)
        response = await session.execute(
            Email.get(
                ids=[email_id],
                properties=[
                    Email.body_structure,
                    Email.text_body,
                    Email.html_body,
                    Email.attachments,
                    Email.has_attachment,
                    Email.body_values,
                    Email.preview,
                ],
                fetch_all_body_values=True,
            ),
        )
        (email,) = response.expect_first().list
        assert email.has_attachment
        assert email.preview == "Please find the invoice attached."
        (text,) = email.text_body
        (markup,) = email.html_body
        assert (text.type, markup.type) == ("text/plain", "text/html")
        assert text.part_id is not None
        assert markup.part_id is not None
        values = email.body_values
        assert values[text.part_id].value == "Please find the invoice attached.\n"
        assert values[markup.part_id].value.startswith("<p>")
        assert not values[text.part_id].is_truncated
        (attachment,) = email.attachments
        assert attachment.name == "invoice.pdf"
        assert attachment.disposition == "attachment"
        assert attachment.size == len(pdf)
        assert attachment.blob_id is not None
        downloaded = b"".join([c async for c in session.download(attachment.blob_id)])
        assert downloaded == pdf

        root = email.body_structure
        assert root.type == "multipart/mixed"
        assert root.part_id is None
        assert root.sub_parts is not None
        alternative, attached = root.sub_parts
        assert alternative.type == "multipart/alternative"
        assert attached.name == "invoice.pdf"
        assert alternative.sub_parts is not None
        plain, html = alternative.sub_parts
        assert (plain.type, plain.part_id) == ("text/plain", text.part_id)
        assert (html.type, html.part_id) == ("text/html", markup.part_id)

    run(server, scenario)


def test_search_with_snippets(server: FakeMailServer) -> None:
    async def scenario(session: JMAPSession) -> None:
        invoice = await import_message(
            session,
            server,
            message("Invoice 42", body="Your invoice is due"),
        )
        _ = await import_message(session, server, message("Lunch", body="Pizza?"))
        searched = Email.text_contains("invoice")
        found = (await session.execute(Email.query(filter=searched))).expect_first()
        assert found.ids == [invoice]
        response = await session.execute(
            SearchSnippet.get(email_ids=[*found.ids, "Egone"], filter=searched),
        )
        answer = response.expect_first()
        (snippet,) = answer.list
        assert snippet.email_id == invoice
        assert snippet.subject == "<mark>Invoice</mark> 42"
        assert snippet.preview == "Your <mark>invoice</mark> is due"
        assert answer.not_found == ["Egone"]

    run(server, scenario)
    assert server.api_requests[-1]["using"] == [CORE_URN, MAIL_URN]


def test_snippets_of_emails_all_found(server: FakeMailServer) -> None:
    async def scenario(session: JMAPSession) -> None:
        invoice = await import_message(session, server, message("Invoice 43"))
        searched = Email.text_contains("invoice")
        response = await session.execute(
            Email.query(filter=searched).then(
                lambda found: SearchSnippet.get(email_ids=found.ids, filter=searched),
            ),
        )
        _, snippets = response.expect_all()
        (snippet,) = snippets.list
        assert snippet.email_id == invoice
        # The server answers notFound: null then (RFC 8621, section 5.1)
        assert snippets.not_found is None

    run(server, scenario)


def test_a_reply_joins_its_thread(server: FakeMailServer) -> None:
    async def scenario(session: JMAPSession) -> None:
        first = await import_message(
            session,
            server,
            message("Plans", message_id="plans.1"),
            received_at=JUNE,
        )
        reply = await import_message(
            session,
            server,
            message(
                "Re: Plans", message_id="plans.2", in_reply_to="plans.1@example.com"
            ),
            received_at=JUNE + HOUR,
        )
        other = await import_message(
            session,
            server,
            message("Something else"),
            received_at=JUNE + 2 * HOUR,
        )
        got = await session.execute(
            Email.get(ids=[first, reply], properties=[Email.thread_id]),
        )
        thread_ids = {email.thread_id for email in got.expect_first().list}
        assert len(thread_ids) == 1
        threads = await session.execute(Thread.get(ids=[*thread_ids]))
        (thread,) = threads.expect_first().list
        assert thread.email_ids == [first, reply]
        collapsed = await session.execute(
            Email.query(sort=[Email.received_at], collapse_threads=True),
        )
        assert collapsed.expect_first().ids == [first, other]

    run(server, scenario)


def test_organise_mailboxes(server: FakeMailServer) -> None:
    async def scenario(session: JMAPSession) -> None:
        made = await session.execute(
            Mailbox.set(create={"new": Mailbox(name="Projects")}),
        )
        answer = made.expect_first()
        assert answer.created is not None
        projects = answer.created["new"].id
        since = answer.new_state

        renamed = await session.execute(
            Mailbox.set(
                if_in_state=since,
                update={projects: {Mailbox.name: "Archive", Mailbox.sort_order: 5}},
            ),
        )
        assert renamed.expect_first().updated == {projects: None}
        assert server.mailboxes[projects].sort_order == 5
        changes = (await session.execute(Mailbox.changes(since))).expect_first()
        assert changes.updated == [projects]
        assert changes.updated_properties is None

        # Mail arriving changes only its counts
        _ = await import_message(session, server, message("Old"), mailbox="Archive")
        counted = await session.execute(Mailbox.changes(changes.new_state))
        assert counted.expect_first().updated == [projects]
        assert counted.expect_first().updated_properties == COUNTS
        got = await session.execute(Mailbox.get(ids=[projects]))
        (archive,) = got.expect_first().list
        # Unread, as it has no $seen
        assert (archive.total_emails, archive.unread_emails) == (1, 1)

        kept = await session.execute(Mailbox.set(destroy=[projects]))
        refusals = kept.expect_first().not_destroyed
        assert refusals is not None
        assert refusals[projects].type == "mailboxHasEmail"
        gone = await session.execute(
            Mailbox.set(destroy=[projects], on_destroy_remove_emails=True),
        )
        assert gone.expect_first().destroyed == [projects]
        assert projects not in server.mailboxes

    run(server, scenario)
    # The email, in no other mailbox, went with it
    assert server.emails == {}


def test_read_headers_in_their_forms(server: FakeMailServer) -> None:
    data = message(
        "Team news",
        to="Team: Bob <bob@example.com>, carol@example.com;, Alice <alice@example.com>",
    )

    async def scenario(session: JMAPSession) -> None:
        email_id = await import_message(session, server, data)
        response = await session.execute(
            Email.get(
                ids=[email_id],
                properties=[
                    Email.header(header=Header.TO, as_type=Addresses),
                    Email.header(header=Header.TO, as_type=GroupedAddresses),
                    Email.header(header="X-Absent"),
                    Email.header(header="X-Absent", as_type=Text),
                    Email.header(header="X-Absent", all=True),
                ],
            ),
        )
        (email,) = response.expect_first().list
        to = email.header(header=Header.TO, as_type=Addresses)
        assert to is not None
        assert [(a.name, a.email) for a in to] == [
            ("Bob", "bob@example.com"),
            (None, "carol@example.com"),
            ("Alice", "alice@example.com"),
        ]
        groups = email.header(header=Header.TO, as_type=GroupedAddresses)
        assert groups is not None
        assert [(g.name, [a.email for a in g.addresses]) for g in groups] == [
            ("Team", ["bob@example.com", "carol@example.com"]),
            (None, ["alice@example.com"]),
        ]
        # A header the message hasn't: null, whatever the form (RFC 8621, 4.1.3)
        assert email.header(header="X-Absent") is None
        assert email.header(header="X-Absent", as_type=Text) is None
        assert email.header(header="X-Absent", all=True) == []

    run(server, scenario)


def test_parse_an_attached_message(server: FakeMailServer) -> None:
    forwarded = message("Plans", sender="Carol <carol@example.com>", body="At noon")
    data = message("Fwd: Plans", attached=forwarded)

    async def scenario(session: JMAPSession) -> None:
        email_id = await import_message(session, server, data)
        got = await session.execute(
            Email.get(ids=[email_id], properties=[Email.attachments]),
        )
        (email,) = got.expect_first().list
        (attachment,) = email.attachments
        assert attachment.type == "message/rfc822"
        assert attachment.blob_id is not None
        pdf = await session.upload(
            b"%PDF-1.7 not really", content_type="application/pdf"
        )
        assert pdf.blob_id is not None
        response = await session.execute(
            Email.parse(
                [attachment.blob_id, pdf.blob_id, "Bgone"],
                properties=[
                    Email.id,
                    Email.subject,
                    Email.from_,
                    Email.text_body,
                    Email.body_values,
                ],
                fetch_text_body_values=True,
            ),
        )
        answer = response.expect_first()
        assert answer.parsed is not None
        parsed = answer.parsed[attachment.blob_id]
        # Not in the store, so it has no id (RFC 8621, section 4.9)
        assert parsed.id is None
        assert parsed.subject == "Plans"
        assert parsed.from_ is not None
        assert [(a.name, a.email) for a in parsed.from_] == [
            ("Carol", "carol@example.com"),
        ]
        (text,) = parsed.text_body
        assert text.part_id is not None
        assert parsed.body_values[text.part_id].value == "At noon\n"
        assert answer.not_parsable == [pdf.blob_id]
        assert answer.not_found == ["Bgone"]

    run(server, scenario)


REQUESTS: dict[str, Callable[[], AnyChain]] = {
    "Email": lambda: Email.get(ids=[]),
    "Email/parse": lambda: Email.parse(["Bnone"]),
    "Mailbox": lambda: Mailbox.get(ids=[]),
    "Thread": lambda: Thread.get(ids=[]),
    "SearchSnippet": lambda: SearchSnippet.get(email_ids=["Enone"]),
}


@pytest.mark.parametrize("data_type", REQUESTS)
def test_mail_requests_use_the_mail_capability(
    server: FakeMailServer,
    data_type: str,
) -> None:
    async def scenario(session: JMAPSession) -> None:
        response = await session.execute(REQUESTS[data_type]())
        assert len(response.expect_all()) == 1

    run(server, scenario)
    (request,) = server.api_requests
    assert request["using"] == [CORE_URN, MAIL_URN]
