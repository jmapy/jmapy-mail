# Copyright (c) 2026 Nathan Zilora
# SPDX-License-Identifier: MIT

from jmapy.session import JMAPSession

from jmapy.capability.mail import Email, Mailbox, MailCapability, SearchSnippet, Thread
from jmapy.capability.mail import __all__ as exported
from jmapy.capability.mail.mailbox import MailboxChangesResponse
from tests.fakes import ACCOUNT, MAIL_ACCOUNT_SETTINGS, MAIL_URN, FakeMailServer, run


def test_the_capability() -> None:
    assert MailCapability.URN == "urn:ietf:params:jmap:mail"
    assert set(MailCapability.DATA_TYPES) == {Email, Mailbox, SearchSnippet, Thread}
    assert set(exported) >= {"MailCapability", "Email", "Mailbox", "SearchSnippet"}
    assert MailboxChangesResponse.__name__ == "MailboxChangesResponse"


def test_the_session_runs_the_capability(server: FakeMailServer) -> None:
    async def scenario(session: JMAPSession) -> None:
        mail = session.capabilities[MAIL_URN]
        assert isinstance(mail, MailCapability)
        assert mail.session is session
        # The session's value of the capability is an empty object
        assert mail.settings.model_dump() == {}

    run(server, scenario)


def test_the_account_has_the_mail_limits(server: FakeMailServer) -> None:
    # RFC 8621 (section 1.3.1) puts them in the account's capabilities
    async def scenario(session: JMAPSession) -> None:
        mail = session.capabilities[MAIL_URN]
        assert isinstance(mail, MailCapability)
        settings = mail.account_settings(ACCOUNT)
        assert (
            settings.max_size_mailbox_name
            == MAIL_ACCOUNT_SETTINGS["maxSizeMailboxName"]
        )
        assert settings.may_create_top_level_mailbox

    run(server, scenario)


def test_account_settings_read_the_account_fields() -> None:
    settings = MailCapability.AccountInformation.model_validate(MAIL_ACCOUNT_SETTINGS)
    assert settings.model_dump() == {
        "max_mailboxes_per_email": None,
        "max_mailbox_depth": 10,
        "max_size_mailbox_name": 255,
        "max_size_attachments_per_email": 50_000_000,
        "email_query_sort_options": ["receivedAt", "size", "subject"],
        "may_create_top_level_mailbox": True,
    }
