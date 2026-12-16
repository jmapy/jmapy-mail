# Copyright (c) 2026 Nathan Zilora
# SPDX-License-Identifier: MIT

from collections.abc import Iterable
from typing import Any, Self, override

from jmapy.models import ID
from jmapy.orm import (
    DataType,
    GettableData,
    ListReference,
    NullListReference,
    NullReference,
    Reference,
)
from jmapy.orm.base import (
    DEFAULT,
    DEFAULT_ACCOUNT,
    MethodCall,
    MethodChain,
    _DataType,  # pyright: ignore[reportPrivateUsage]
    bind_arg,
)
from jmapy.orm.filtering import FilterCondition, FilterOperator


class SnippetResponse[T](_DataType):
    """The result of ``SearchSnippet/get`` (RFC 8621, section 5.1)."""

    account_id = Reference[Self, str](str)  # pyright: ignore[reportUnannotatedClassAttribute]
    list = ListReference[Self, T](T)  # pyright: ignore[reportUnannotatedClassAttribute]
    # Null when every email was found (RFC 8621, section 5.1)
    not_found = NullListReference[Self, ID](ID)  # pyright: ignore[reportUnannotatedClassAttribute]


class SearchSnippet(  # pyright: ignore[reportUnsafeMultipleInheritance]
    GettableData, DataType
):
    """
    Where a search matched an email (RFC 8621, section 5).

    Its subject, and the part of its body that matched, HTML-escaped and with the
    matches in ``<mark>`` tags; each None if the search didn't match it.
    """

    email_id: Reference[Self, ID] = Reference(ID)
    subject: NullReference[Self, str] = NullReference(str)
    preview: NullReference[Self, str] = NullReference(str)

    @override
    @classmethod
    def get(  # pyright: ignore[reportIncompatibleMethodOverride]
        cls,
        email_ids: Iterable[ID] | ListReference[Any, ID] | None,
        filter: FilterOperator | FilterCondition | None = None,
        account_id: ID | Reference[Any, ID] | DEFAULT_ACCOUNT = DEFAULT,
    ) -> MethodChain[SnippetResponse[Self]]:
        """
        Get the snippets of `email_ids` for `filter` (``SearchSnippet/get``).

        Pass the filter the emails were found with.
        """
        model_name = getattr(cls, "__data_type_name__", cls.__name__)
        method_name = f"{model_name}/get"

        return MethodChain[SnippetResponse[Self]](
            [
                MethodCall(
                    method_name,
                    {
                        **bind_arg("accountId", account_id),
                        **bind_arg("emailIds", email_ids),
                        **bind_arg("filter", filter),
                    },
                    cls.__new_call_id__(),
                    SnippetResponse[cls],
                    None,
                )
            ]
        )
