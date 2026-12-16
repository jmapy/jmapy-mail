Examples
========

Each example runs in a session started as in :doc:`usage`, with these imports:

.. code-block:: python

   from pathlib import Path

   from jmapy.orm import and_
   from jmapy.orm.filtering import Comparator

   from jmapy.capability.mail import Email, EmailImport, Mailbox, SearchSnippet
   from jmapy.capability.mail.email import Keywords

Find the inbox
--------------

.. code-block:: python

   response = await session.execute(
       Mailbox.query(
           filter=Mailbox.with_role("inbox")
       ).then(
           lambda found: Mailbox.get(found.ids)
       )
   )
   _, mailboxes = response.expect_all()
   inbox = mailboxes.list[0]
   print(inbox.name, inbox.total_emails, inbox.unread_emails)

The query and the get go to the server in one request: ``found.ids`` is a
result reference, which the server fills in. Other roles are ``"sent"``,
``"drafts"``, ``"trash"``, ``"junk"`` and ``"archive"``.

List the newest emails
----------------------

.. code-block:: python

   response = await session.execute(
       Email.query(
           filter=Email.in_mailbox(inbox.id),
           sort=[
               Comparator(
                   Email.received_at.attr_name,
                   is_ascending=False
               )
           ],
           limit=20
       ).then(
           lambda found: Email.get(
               found.ids,
               properties=[
                   Email.subject,
                   Email.from_,
                   Email.received_at,
                   Email.keywords
               ]
           )
       )
   )
   _, emails = response.expect_all()
   for email in emails.list:
       sender = email.from_[0].email if email.from_ else "(no sender)"
       unread = Keywords.SEEN not in email.keywords
       print(email.received_at, sender, email.subject, "(unread)" if unread else "")

For only the unread ones, filter on the keyword too:
``filter=and_(Email.in_mailbox(inbox.id), Email.not_keyword(Keywords.SEEN))``.

To go through every email that matches, leave ``limit`` out and iterate
``response.paginate(Email)``, which fetches the pages the server left out:

.. code-block:: python

   async for email in response.paginate(Email):
       print(email.subject)

Read an email's text
--------------------

.. code-block:: python

   response = await session.execute(
       Email.get(
           [email_id],
           properties=[Email.subject, Email.text_body, Email.body_values],
           fetch_text_body_values=True
       )
   )
   (email,) = response.expect_first().list
   for part in email.text_body:
       if part.part_id is not None:
           print(email.body_values[part.part_id].value)

``text_body`` lists the parts to show as plain text, and ``html_body`` those to
show as HTML, whose text ``fetch_html_body_values=True`` fetches.
``max_body_value_bytes`` cuts each value short, and marks it ``is_truncated``.

Search, with the matches highlighted
------------------------------------

.. code-block:: python

   search = Email.text_contains("invoice")
   response = await session.execute(
       Email.query(
           filter=search,
           limit=10
       ).then(
           lambda found: SearchSnippet.get(
               found.ids,
               filter=search
           )
       )
   )
   _, snippets = response.expect_all()
   for snippet in snippets.list:
       print(snippet.email_id, snippet.subject, snippet.preview)

The subject and preview are HTML, with the matches in ``<mark>`` tags:
``Your <mark>invoice</mark> is due``. Either is None if the search didn't match
it.

Mark as read, flag, move and delete
-----------------------------------

.. code-block:: python

   response = await session.execute(
       Email.set(
           update={
               email_id: {
                   Email.keywords[Keywords.SEEN]: True,
                   Email.keywords[Keywords.FLAGGED]: True
               },
               other_id: {
                   Email.mailbox_ids: {archive_id: True}
               }
           },
           destroy=[spam_id]
       )
   )
   result = response.expect_first()
   for failed_id, error in (result.not_updated or {}).items():
       print(failed_id, error.type)

``Email.keywords[Keywords.SEEN]`` patches one keyword and leaves the rest: True
sets it, None removes it. Setting ``Email.mailbox_ids`` whole moves the email
to those mailboxes only. To move it from one mailbox to another and leave it in
the rest, patch both: ``Email.mailbox_ids[inbox.id]: None`` and
``Email.mailbox_ids[archive_id]: True``.

``destroy`` deletes for good. To delete as a mail app does, move the email to
the mailbox whose role is ``"trash"``.

Download attachments
--------------------

.. code-block:: python

   response = await session.execute(
       Email.get(
           [email_id],
           properties=[Email.blob_id, Email.attachments]
       )
   )
   (email,) = response.expect_first().list
   for attachment in email.attachments:
       if attachment.blob_id is None:
           continue
       data = b"".join(
           [chunk async for chunk in session.download(attachment.blob_id)]
       )
       print(attachment.name, attachment.type, len(data))

   message = b"".join([chunk async for chunk in session.download(email)])

The last line downloads the whole message, as the server received it: an email's
``blob_id`` is its raw RFC 5322 form.

Import a message
----------------

.. code-block:: python

   blob = await session.upload(
       Path("message.eml").read_bytes(),
       content_type="message/rfc822"
   )
   assert blob.blob_id is not None
   response = await session.execute(
       Email.import_(
           {
               "new": EmailImport(
                   blob_id=blob.blob_id,
                   mailbox_ids={inbox.id: True},
                   keywords={Keywords.SEEN: True}
               )
           }
       )
   )
   imported = response.expect_first()
   if imported.created:
       print("Imported as", imported.created["new"].id)

An import keeps the message as it is, every header included. ``received_at=``
sets when it was received, as for a migration; by default, it is now.

Create, rename and delete a mailbox
-----------------------------------

.. code-block:: python

   response = await session.execute(
       Mailbox.set(
           create={
               "new": Mailbox(
                   name="Receipts",
                   parent_id=inbox.id
               )
           }
       )
   )
   created = response.expect_first().created
   assert created is not None
   receipts_id = created["new"].id

   await session.execute(
       Mailbox.set(
           update={receipts_id: {Mailbox.name: "Invoices"}}
       )
   )

   await session.execute(
       Mailbox.set(
           destroy=[receipts_id],
           on_destroy_remove_emails=True
       )
   )

Without ``on_destroy_remove_emails``, the server refuses to delete a mailbox
that has emails. With it, emails in no other mailbox are deleted too.
