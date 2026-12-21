jmapy-mail
==========

The JMAP Mail capability (RFC 8621) for `jmapy <https://jmapy.github.io/jmapy/>`_,
the asyncio JMAP client. It adds the mail data types, `.Mailbox`, `.Thread`,
`.Email` and `.SearchSnippet`, with their methods, filters and models, typed like
the rest of jmapy.

.. code-block:: python

   async with start_session(login, MailCapability) as session:
       response = await session.execute(
           Email.query(
               filter=Email.text_contains("invoice"),
               limit=10
           ).then(
               lambda found: Email.get(
                   found.ids,
                   properties=[Email.subject]
               )
           )
       )
       _, emails = response.expect_all()
       for email in emails.list:
           print(email.subject)

Install
-------

.. code-block:: console

   $ pip install jmapy-mail

This installs jmapy too, and ``uv add jmapy-mail`` works the same. It needs
Python 3.12 or later, and installs as ``jmapy.capability.mail``.

.. toctree::
   :maxdepth: 2

   usage
   examples
   api

.. toctree::
   :caption: Other jmapy packages

   jmapy <https://jmapy.github.io/jmapy/>
   jmapy-submission <https://jmapy.github.io/jmapy-submission/>
   jmapy-vacationresponse <https://jmapy.github.io/jmapy-vacationresponse/>
   jmapy-mdn <https://jmapy.github.io/jmapy-mdn/>
   jmapy-quota <https://jmapy.github.io/jmapy-quota/>
   jmapy-contacts <https://jmapy.github.io/jmapy-contacts/>
   jmapy-sieve <https://jmapy.github.io/jmapy-sieve/>
   jmapy-stalwart <https://jmapy.github.io/jmapy-stalwart/>
