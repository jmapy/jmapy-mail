# Copyright (c) 2026 Nathan Zilora
# SPDX-License-Identifier: MIT

from collections.abc import Iterable, Mapping
from typing import Any, Self, override

from jmapy.models import ID
from jmapy.orm import (
    ChangesResponse,
    DataType,
    DictReference,
    ListReference,
    NullListReference,
    NullReference,
    QueryableData,
    QueryChangableData,
    QueryResponse,
    Reference,
    SetResponse,
    SettableData,
)
from jmapy.orm.base import (
    DEFAULT,
    DEFAULT_ACCOUNT,
    MethodCall,
    MethodChain,
    bind_arg,
)
from jmapy.orm.filtering import Comparator, FilterCondition, FilterOperator
from jmapy.orm.set import Patch, resolve_update
from jmapy.repository import CachableDataType


class MailboxRights(DataType):
    """What the user may do in a mailbox, its ``myRights`` (RFC 8621, section 2)."""

    may_read_items: Reference[Self, bool] = Reference(bool)
    may_add_items: Reference[Self, bool] = Reference(bool)
    may_remove_items: Reference[Self, bool] = Reference(bool)
    may_set_seen: Reference[Self, bool] = Reference(bool)
    may_set_keywords: Reference[Self, bool] = Reference(bool)
    may_create_child: Reference[Self, bool] = Reference(bool)
    may_rename: Reference[Self, bool] = Reference(bool)
    may_delete: Reference[Self, bool] = Reference(bool)
    may_submit: Reference[Self, bool] = Reference(bool)


class MailboxChangesResponse(ChangesResponse):
    """
    The result of ``Mailbox/changes`` (RFC 8621, section 2.2).

    `updated_properties` names the counts that may have changed when only counts
    did, such as when mail arrives; else it is None.
    """

    updated_properties: NullListReference[Self, str] = NullListReference[Self, str](str)


class Mailbox(  # pyright: ignore[reportUnsafeMultipleInheritance]
    CachableDataType, QueryableData, QueryChangableData, SettableData, DataType
):
    """
    A named set of emails, such as the inbox (RFC 8621, section 2).

    Its `role` says what it is for, such as ``"inbox"``, ``"sent"``, ``"drafts"``,
    ``"trash"`` or ``"junk"``. A new one needs only a name; the server sets the
    rest. ``await session.add_repo(Mailbox)`` keeps a copy of them all.
    """

    # The defaults are RFC 8621's (section 2), for the constructor: what isn't
    # given isn't sent, and the server applies them. The server sets the rest.
    id: Reference[Self, str] = Reference(str, init=False)  # pyright: ignore[reportIncompatibleVariableOverride]
    name: Reference[Self, str] = Reference(str)
    parent_id: NullReference[Self, ID] = NullReference(ID, default=None)
    role: NullReference[Self, str] = NullReference(str, default=None)
    sort_order: Reference[Self, int] = Reference(int, default=0)
    total_emails: Reference[Self, int] = Reference(int, init=False)
    unread_emails: Reference[Self, int] = Reference(int, init=False)
    total_threads: Reference[Self, int] = Reference(int, init=False)
    unread_threads: Reference[Self, int] = Reference(int, init=False)
    my_rights: Reference[Self, MailboxRights] = Reference(MailboxRights, init=False)
    is_subscribed: Reference[Self, bool] = Reference(bool, default=True)

    @override
    @classmethod
    def changes(  # pyright: ignore[reportIncompatibleMethodOverride]
        cls,
        since_state: str | Reference[Any, str],
        max_changes: int | Reference[Any, int] | None = None,
        account_id: ID | Reference[Any, ID] | DEFAULT_ACCOUNT = DEFAULT,
    ) -> MethodChain[MailboxChangesResponse]:
        """Get the mailboxes that changed since `since_state` (``Mailbox/changes``)."""
        return MethodChain(
            [
                MethodCall(
                    f"{cls.__name__}/changes",
                    {
                        **bind_arg("accountId", account_id),
                        **bind_arg("sinceState", since_state),
                        **(
                            bind_arg("maxChanges", max_changes)
                            if max_changes is not None
                            else {}
                        ),
                    },
                    cls.__new_call_id__(),
                    MailboxChangesResponse,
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
        sort_as_tree: bool | Reference[Any, bool] | None = None,
        filter_as_tree: bool | Reference[Any, bool] | None = None,
    ) -> MethodChain[QueryResponse]:
        """
        Find mailboxes (``Mailbox/query``, RFC 8621, section 2.3).

        With ``sort_as_tree``, each mailbox comes after its parent; with
        ``filter_as_tree``, one whose parent the filter leaves out is left out too.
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
                        **bind_arg("sortAsTree", sort_as_tree),
                        **bind_arg("filterAsTree", filter_as_tree),
                    },
                    cls.__new_call_id__(),
                    QueryResponse,
                    None,
                )
            ]
        )

    @classmethod
    def with_parent(cls, parent_id: ID | None) -> FilterCondition:
        """Match the children of `parent_id`, or with None the top-level mailboxes."""
        return FilterCondition("parentId", parent_id)

    @classmethod
    def name_contains(cls, text: str) -> FilterCondition:
        """Match the mailboxes with `text` in their name (``name``)."""
        return FilterCondition("name", text)

    @classmethod
    def with_role(cls, role: str | None) -> FilterCondition:
        """Match the mailbox with `role`, or with None those without one."""
        return FilterCondition("role", role)

    @classmethod
    def has_any_role(cls, has: bool) -> FilterCondition:
        """Match the mailboxes with a role, or with `has` False those without."""
        return FilterCondition("hasAnyRole", has)

    @classmethod
    def subscribed(cls, is_subscribed: bool) -> FilterCondition:
        """Match the mailboxes the user is subscribed to, or with False isn't."""
        return FilterCondition("isSubscribed", is_subscribed)

    @override
    @classmethod
    def set(  # pyright: ignore[reportIncompatibleMethodOverride]
        cls,
        if_in_state: str | Reference[Any, str] | None = None,
        create: Mapping[ID, Self] | DictReference[Any, ID, Self] | None = None,
        update: Mapping[ID, Patch[Self]] | None = None,
        destroy: Iterable[ID] | ListReference[Any, ID] | None = None,
        account_id: ID | Reference[Any, ID] | DEFAULT_ACCOUNT = DEFAULT,
        on_destroy_remove_emails: bool | Reference[Any, bool] | None = None,
    ) -> MethodChain[SetResponse[Self]]:
        """
        Create, update and destroy mailboxes (``Mailbox/set``, RFC 8621, section 2.5).

        Updates are patches, as for every type's ``set`` in jmapy: by property,
        ``Mailbox.name``, or by path, ``"name"``. With ``on_destroy_remove_emails``,
        destroying a mailbox that has emails removes them from it, and destroys
        those in no other mailbox; without, the server refuses to destroy it.
        """
        method_name = f"{cls.__name__}/set"
        resolved_updates = None if update is None else resolve_update(update)

        return MethodChain(
            [
                MethodCall(
                    method_name,
                    {
                        **bind_arg("accountId", account_id),
                        **bind_arg("ifInState", if_in_state),
                        **bind_arg("create", create),
                        **bind_arg("update", resolved_updates),
                        **bind_arg("destroy", destroy),
                        **bind_arg("onDestroyRemoveEmails", on_destroy_remove_emails),
                    },
                    cls.__new_call_id__(),
                    SetResponse[cls],
                    None,
                )
            ]
        )
