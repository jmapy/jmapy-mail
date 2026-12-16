# Copyright (c) 2026 Nathan Zilora
# SPDX-License-Identifier: MIT

from jmapy.orm import GetResponse
from jmapy.orm.base import DEFAULT
from pydantic import TypeAdapter

from jmapy.capability.mail import Email, SearchSnippet, Thread
from jmapy.capability.mail.search_snippet import SnippetResponse


def test_get_snippets_for_emails() -> None:
    (call,) = SearchSnippet.get(
        email_ids=["E1", "E2"],
        filter=Email.text_contains("invoice"),
        account_id="a1",
    ).calls
    assert call.method_name == "SearchSnippet/get"
    assert call.resp_cls is SnippetResponse[SearchSnippet]
    assert call.args == {
        "accountId": "a1",
        "emailIds": ["E1", "E2"],
        "filter": {"text": "invoice"},
    }


def test_get_snippets_for_the_emails_of_a_query() -> None:
    query, snippets = (
        Email.query(filter=Email.text_contains("invoice"))
        .then(lambda found: SearchSnippet.get(email_ids=found.ids))
        .calls
    )
    assert snippets.args == {
        "accountId": DEFAULT,
        "#emailIds": {"resultOf": query.call_id, "name": "Email/query", "path": "/ids"},
    }


def test_snippet_response() -> None:
    response = TypeAdapter(SnippetResponse[SearchSnippet]).validate_python(
        {
            "accountId": "a1",
            "list": [
                {
                    "emailId": "E1",
                    "subject": "<mark>Invoice</mark> 42",
                    "preview": None,
                },
            ],
            "notFound": ["E2"],
        },
    )
    assert response.account_id == "a1"
    (snippet,) = response.list
    assert (snippet.email_id, snippet.subject, snippet.preview) == (
        "E1",
        "<mark>Invoice</mark> 42",
        None,
    )
    assert response.not_found == ["E2"]


def test_snippet_response_with_every_email_found() -> None:
    # notFound is null then (RFC 8621, section 5.1)
    response = TypeAdapter(SnippetResponse[SearchSnippet]).validate_python(
        {"accountId": "a1", "list": [], "notFound": None},
    )
    assert response.not_found is None


def test_get_threads() -> None:
    (call,) = Thread.get(ids=["T1"]).calls
    assert call.method_name == "Thread/get"
    assert call.args == {"accountId": DEFAULT, "ids": ["T1"]}
    response = TypeAdapter(GetResponse[Thread]).validate_python(
        {
            "accountId": "a1",
            "state": "s1",
            "notFound": [],
            "list": [{"id": "T1", "emailIds": ["E1", "E2"]}],
        },
    )
    (thread,) = response.list
    assert (thread.id, thread.email_ids) == ("T1", ["E1", "E2"])
