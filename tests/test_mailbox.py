# Copyright (c) 2026 Nathan Zilora
# SPDX-License-Identifier: MIT

from collections.abc import Callable

import pytest
from jmapy.orm import GetResponse
from jmapy.orm.base import DEFAULT
from jmapy.orm.filtering import Comparator, FilterCondition
from jmapy.orm.query import QueryResponse
from jmapy.orm.set import SetResponse
from pydantic import TypeAdapter

from jmapy.capability.mail import Mailbox
from jmapy.capability.mail.mailbox import MailboxChangesResponse

RIGHTS = {
    "mayReadItems": True,
    "mayAddItems": True,
    "mayRemoveItems": False,
    "maySetSeen": True,
    "maySetKeywords": True,
    "mayCreateChild": False,
    "mayRename": False,
    "mayDelete": False,
    "maySubmit": True,
}


def test_changes_since_a_state() -> None:
    (call,) = Mailbox.changes("s3", max_changes=10, account_id="a1").calls
    assert call.method_name == "Mailbox/changes"
    assert call.resp_cls is MailboxChangesResponse
    assert call.args == {"accountId": "a1", "sinceState": "s3", "maxChanges": 10}


def test_changes_without_a_limit() -> None:
    assert Mailbox.changes("s3").calls[0].args == {
        "accountId": DEFAULT,
        "sinceState": "s3",
    }


def test_changes_response() -> None:
    response = TypeAdapter(MailboxChangesResponse).validate_python(
        {
            "accountId": "a1",
            "oldState": "s3",
            "newState": "s4",
            "hasMoreChanges": False,
            "created": ["M9"],
            "updated": ["M1"],
            "destroyed": [],
            "updatedProperties": ["totalEmails", "unreadEmails"],
        },
    )
    assert (response.created, response.updated, response.destroyed) == (
        ["M9"],
        ["M1"],
        [],
    )
    assert response.updated_properties == ["totalEmails", "unreadEmails"]


def test_query_as_a_tree() -> None:
    (call,) = Mailbox.query(
        filter=Mailbox.has_any_role(has=False),
        sort=[Mailbox.sort_order, Comparator("name")],
        position=0,
        anchor="M1",
        anchor_offset=1,
        limit=5,
        calculate_total=True,
        account_id="a1",
        sort_as_tree=True,
        filter_as_tree=False,
    ).calls
    assert call.method_name == "Mailbox/query"
    assert call.resp_cls is QueryResponse
    assert call.args == {
        "accountId": "a1",
        "filter": {"hasAnyRole": False},
        "sort": [{"property": "sortOrder"}, {"property": "name"}],
        "position": 0,
        "anchor": "M1",
        "anchorOffset": 1,
        "limit": 5,
        "calculateTotal": True,
        "sortAsTree": True,
        "filterAsTree": False,
    }


def test_query_without_arguments_sends_only_the_account() -> None:
    assert Mailbox.query().calls[0].args == {"accountId": DEFAULT}


FILTERS: dict[str, tuple[Callable[[], FilterCondition], dict[str, object]]] = {
    "parentId": (lambda: Mailbox.with_parent("M1"), {"parentId": "M1"}),
    "parentId, top level": (lambda: Mailbox.with_parent(None), {"parentId": None}),
    "name": (lambda: Mailbox.name_contains("Proj"), {"name": "Proj"}),
    "role": (lambda: Mailbox.with_role("archive"), {"role": "archive"}),
    "role, none": (lambda: Mailbox.with_role(None), {"role": None}),
    "hasAnyRole": (lambda: Mailbox.has_any_role(has=True), {"hasAnyRole": True}),
    "isSubscribed": (
        lambda: Mailbox.subscribed(is_subscribed=False),
        {"isSubscribed": False},
    ),
}


@pytest.mark.parametrize("name", FILTERS)
def test_filter_conditions(name: str) -> None:
    condition, expected = FILTERS[name]
    assert condition().to_dict() == expected


def test_set_patches_properties_by_their_names() -> None:
    (call,) = Mailbox.set(
        if_in_state="s4",
        create={"new": Mailbox(name="Projects", parent_id="M2")},
        update={"M1": {Mailbox.name: "Archive", Mailbox.parent_id: "M2"}},
        destroy=["M3"],
        on_destroy_remove_emails=True,
    ).calls
    assert call.method_name == "Mailbox/set"
    assert call.resp_cls is SetResponse[Mailbox]
    assert call.args == {
        "accountId": DEFAULT,
        "ifInState": "s4",
        "create": {"new": {"name": "Projects", "parentId": "M2"}},
        "update": {"M1": {"name": "Archive", "parentId": "M2"}},
        "destroy": ["M3"],
        "onDestroyRemoveEmails": True,
    }


def test_set_patches_properties_by_their_paths() -> None:
    # As every type's /set in jmapy: a string is the path the patch sends
    (call,) = Mailbox.set(update={"M1": {"name": "Archive", "sortOrder": 5}}).calls
    assert call.args["update"] == {"M1": {"name": "Archive", "sortOrder": 5}}


def test_create_sends_only_what_is_given() -> None:
    # The server applies the defaults of the rest (RFC 8621, section 2)
    (call,) = Mailbox.set(create={"new": Mailbox(name="Projects")}).calls
    assert call.args["create"] == {"new": {"name": "Projects"}}


def test_set_without_updates() -> None:
    assert Mailbox.set(destroy=["M3"]).calls[0].args == {
        "accountId": DEFAULT,
        "destroy": ["M3"],
    }


def test_parse_a_mailbox() -> None:
    response = TypeAdapter(GetResponse[Mailbox]).validate_python(
        {
            "accountId": "a1",
            "state": "s1",
            "notFound": [],
            "list": [
                {
                    "id": "M1",
                    "name": "Inbox",
                    "parentId": None,
                    "role": "inbox",
                    "sortOrder": 1,
                    "totalEmails": 12,
                    "unreadEmails": 3,
                    "totalThreads": 9,
                    "unreadThreads": 2,
                    "myRights": RIGHTS,
                    "isSubscribed": True,
                },
            ],
        },
    )
    (inbox,) = response.list
    assert (inbox.id, inbox.name, inbox.parent_id, inbox.role, inbox.sort_order) == (
        "M1",
        "Inbox",
        None,
        "inbox",
        1,
    )
    assert (inbox.total_emails, inbox.unread_emails) == (12, 3)
    assert (inbox.total_threads, inbox.unread_threads) == (9, 2)
    assert inbox.is_subscribed
    rights = inbox.my_rights
    assert [
        rights.may_read_items,
        rights.may_add_items,
        rights.may_remove_items,
        rights.may_set_seen,
        rights.may_set_keywords,
        rights.may_create_child,
        rights.may_rename,
        rights.may_delete,
        rights.may_submit,
    ] == list(RIGHTS.values())
