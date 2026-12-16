Using it with jmapy
===================

jmapy-mail adds only the mail data types. The rest is jmapy's: logins, sessions,
method chains and result references, paging, uploads, downloads and push. If you
are new to jmapy, its `quickstart
<https://jmapy.github.io/jmapy/guide/quickstart.html>`_ explains those. This
page covers what jmapy-mail adds.

Starting a session
------------------

Pass `.MailCapability` to ``start_session``, along with any other capability you
use. A request about a mail type then names the mail capability in its
``using`` by itself.

.. code-block:: python

   import asyncio

   from jmapy.auth import BasicLogin
   from jmapy.session import start_session

   from jmapy.capability.mail import MailCapability, Mailbox


   async def main() -> None:
       login = BasicLogin("me@example.com", "secret")
       async with start_session(login, MailCapability) as session:
           response = await session.execute(
               Mailbox.get()
           )
           for mailbox in response.expect_first().list:
               print(mailbox.name, mailbox.unread_emails)


   asyncio.run(main())

The server's limits for an account, such as the size of attachments an email
may have, are in its `.MailAccountSettings`:

.. code-block:: python

   account_id = session.primary_account(MailCapability)
   assert account_id is not None
   limits = session.capability(MailCapability).account_settings(account_id)
   print(limits.max_size_attachments_per_email)

The data types
--------------

Each data type is a class with a class method for each of its JMAP methods:

.. list-table::
   :header-rows: 1

   * - Type
     - Methods
   * - `.Mailbox`
     - ``get``, ``changes``, ``query``, ``query_changes``, ``set``
   * - `.Thread`
     - ``get``, ``changes``
   * - `.Email`
     - ``get``, ``changes``, ``query``, ``query_changes``, ``set``, ``copy``,
       ``import_``, ``parse``
   * - `.SearchSnippet`
     - ``get``

A method returns a method chain, which ``.then`` adds calls to and
``session.execute`` sends, as for any jmapy type. The arguments RFC 8621 adds
are keyword arguments in snake_case, such as
``Email.get(..., fetch_text_body_values=True)``,
``Email.query(..., collapse_threads=True)`` and
``Mailbox.set(..., on_destroy_remove_emails=True)``.

The properties are class attributes, also in snake_case. ``Email.from_`` ends
in an underscore, as ``from`` is a Python keyword. Name them in ``properties``
to fetch only those:

.. code-block:: python

   Email.get(
       ids,
       properties=[Email.subject, Email.from_, Email.received_at]
   )

Filters
-------

RFC 8621's filter conditions are class methods, such as
``Email.in_mailbox(mailbox_id)``, ``Email.from_contains("alice")``,
``Email.after(moment)`` and ``Mailbox.with_role("inbox")``. ``and_``, ``or_``
and ``not_`` from ``jmapy.orm`` combine them:

.. code-block:: python

   from jmapy.orm import and_

   from jmapy.capability.mail.email import Keywords

   unread_from_alice = and_(
       Email.in_mailbox(inbox_id),
       Email.from_contains("alice@example.com"),
       Email.not_keyword(Keywords.SEEN)
   )

Dates in filters must be timezone-aware, such as
``datetime.now(UTC) - timedelta(days=7)``.

Keywords and headers
--------------------

`.Keywords` has the registered keywords, such as ``Keywords.SEEN``
(``"$seen"``), for ``Email.keywords`` and the keyword filters. `.Header` has
header names.

`.Email.header` reads any header in a form RFC 8621 parses it as: `.Text`,
`.Addresses`, `.GroupedAddresses`, `.MessageIds`, `.Date` or `.URLs`, or raw without
``as_type``. On the class it gives the property to fetch, and on a fetched
email the value, typed by the form:

.. code-block:: python

   from jmapy.capability.mail.email import Header, URLs

   unsubscribe = Email.header(
       header=Header.LIST_UNSUBSCRIBE,
       as_type=URLs
   )
   response = await session.execute(
       Email.get(
           ids,
           properties=[unsubscribe]
       )
   )
   for email in response.expect_first().list:
       print(email.header(header=Header.LIST_UNSUBSCRIBE, as_type=URLs))

That prints a ``list[str]``, or None for an email without the header. Pass
``all=True`` for every instance of a header instead of the last.

Keeping up with changes
-----------------------

``mailboxes = await session.add_repo(Mailbox)`` keeps a local copy of the
mailboxes, which jmapy updates as the server changes them, and
``session.state_changes(Email, Mailbox)`` tells you when emails or mailboxes
change. jmapy's guides to `repositories
<https://jmapy.github.io/jmapy/guide/repositories.html>`_ and `push
<https://jmapy.github.io/jmapy/guide/push.html>`_ have the details.

Sending email (``EmailSubmission``, RFC 8621 section 7) is not part of this
package.
