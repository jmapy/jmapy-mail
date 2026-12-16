API reference
=============

The methods every data type gets from jmapy, such as ``Email.set`` and
``Mailbox.changes``, are in `jmapy's API reference
<https://jmapy.github.io/jmapy/api/requests.html>`_. This page has what
jmapy-mail adds.

The capability
--------------

.. automodule:: jmapy.capability.mail
   :members: MailCapability, MailAccountSettings, MailSessionSettings

Mailbox
-------

.. automodule:: jmapy.capability.mail.mailbox
   :members:

Thread
------

.. automodule:: jmapy.capability.mail.thread
   :members:

Email
-----

.. automodule:: jmapy.capability.mail.email
   :members:
   :exclude-members: Email

   .. autoclass:: Email
      :members:

      .. automethod:: header(*, header, as_type=None, all=False)

Search snippets
---------------

.. automodule:: jmapy.capability.mail.search_snippet
   :members:
