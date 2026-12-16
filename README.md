# jmapy-mail

The JMAP Mail capability (RFC 8621) for [jmapy](https://github.com/jmapy/jmapy),
the asyncio JMAP client. Pass `MailCapability` to `start_session`, and a
session's requests can use the `Mailbox`, `Thread`, `Email` and `SearchSnippet`
data types, with typed properties, filters and responses:

 - Every method of RFC 8621's data types: `Email/get`, `/query`, `/set`, `/copy`,
   `/import` and `/parse`; `Mailbox/get`, `/query` and `/set`; their `/changes`
   and `/queryChanges`; `Thread/get`; and `SearchSnippet/get`.
 - Every filter condition, as a class method such as `Email.in_mailbox(id)` or
   `Email.after(date)`, combined with jmapy's `and_`, `or_` and `not_`.
 - Headers read in any of the forms RFC 8621 parses them as, such as addresses,
   dates and URLs, typed by the form.

It installs under the `jmapy.capability` namespace, as `jmapy.capability.mail`.

## Quick Example

```py
import asyncio

from jmapy.auth import BasicLogin
from jmapy.orm import and_
from jmapy.orm.filtering import Comparator
from jmapy.session import start_session

from jmapy.capability.mail import Email, MailCapability, Mailbox
from jmapy.capability.mail.email import Keywords


async def main() -> None:
    login = BasicLogin("me@example.com", "secret")
    async with start_session(login, MailCapability) as session:
        response = await session.execute(
            Mailbox.query(
                filter=Mailbox.with_role("inbox")
            ).then(
                lambda found: Mailbox.get(found.ids)
            )
        )
        _, mailboxes = response.expect_all()
        inbox = mailboxes.list[0]

        response = await session.execute(
            Email.query(
                filter=and_(
                    Email.in_mailbox(inbox.id), 
                    Email.not_keyword(Keywords.SEEN)
                ),
                sort=[
                    Comparator(
                        Email.received_at.attr_name,
                        is_ascending=False
                    )
                ],
                limit=10,
            ).then(
                lambda found: Email.get(
                    found.ids, 
                    properties=[Email.subject, Email.from_]
                )
            )
        )
        _, emails = response.expect_all()
        for email in emails.list:
            sender = email.from_[0].email if email.from_ else "?"
            print(sender, "-", email.subject)


asyncio.run(main())
```

The first request finds the mailbox whose role is `inbox` and fetches it. The
second finds the ten newest unread emails in it and fetches their subject and
sender. Each is one round trip: what a lambda passed to `.then` reads from the
earlier call, such as `found.ids`, is a reference the server fills in. jmapy's
[documentation](https://jmapy.github.io/jmapy/) explains sessions, logins and
requests.

## Installation

```sh
pip install jmapy-mail
```

This installs jmapy too. jmapy-mail needs Python 3.12 or later. It is pure
Python, so the same wheel installs on every platform.

## Documentation

The documentation is at <https://jmapy.github.io/jmapy-mail/>: how to use it
with jmapy, examples of common operations, and the API reference.

## License

jmapy-mail is released under the
[MIT License](https://github.com/jmapy/jmapy-mail/blob/main/LICENSE). Copyright
(c) 2026 Nathan Zilora.

## Contributing

Bug reports and pull requests are welcome: open an
[issue](https://github.com/jmapy/jmapy-mail/issues) or a
[pull request](https://github.com/jmapy/jmapy-mail/pulls) on GitHub. A pull
request needs CI to pass, which includes every test at 100% line and branch
coverage, so a change comes with tests for what it adds.

### Setting up

The easiest way is the Nix flake, which takes Python from nixpkgs at the
version in `.python-version` and builds every dependency from `uv.lock`. With
direnv, run `direnv allow` once; without it, use `nix develop`. The dev shell
provides Python, uv and nixfmt, runs `uv sync` if there is no `.venv` yet, and
points git at `.githooks`. Its pre-commit hook runs `nix fmt`, the ruff,
basedpyright and docs checks and the tests, and stages the fixes.

```sh
nix flake check   # sandboxed: every test with 100% coverage, ruff, basedpyright, the docs
nix fmt           # ruff's safe fixes and formatting, nixfmt
nix build         # Python with the library installed, in ./result
nix build .#dist  # the wheel and sdist, in ./result
nix flake update  # upgrade the flake inputs; `uv sync --upgrade` for Python packages
```

Nix only sees files tracked by git, so `git add` new files before running these.

Without Nix, uv is enough: `uv sync` installs the dependencies from `uv.lock`.

```sh
uv run pytest --cov     # the tests, in parallel, with the coverage report
uv run ruff check .     # lint, and `uv run ruff format .` to format
uv run basedpyright     # type-check
uv run --group docs sphinx-build -W docs docs/_build   # the docs
```

The tests never reach a real server. `tests/fakes.py` has an in-memory JMAP
mail server that keeps mailboxes, emails, threads, uploaded blobs and a change
log, and answers the RFC 8621 methods the library sends, as RFC 8620 and 8621
specify. The scenario tests in `tests/test_scenarios.py` run it on 127.0.0.1
and drive it through a real jmapy session, so basic auth, the session
resource, method chains with result references, uploads and downloads all go
over HTTP. The other test files check the arguments each method sends and the
models that parse the answers. `uv run pytest -n0` runs them in one process,
for a debugger.

### CI and releases

GitHub Actions runs `.github/workflows/ci.yml` for every pull request and every
push. It runs Build (`build.yml`), which makes the sdist and the wheel, then
Test (`test.yml`), which runs ruff, basedpyright and every test at 100%
coverage, builds the docs, and installs the wheel on its own under each
supported Python to run the suite against it. jmapy-mail is pure Python, so the
one wheel is for every platform. A push to `main` also deploys the docs to
GitHub Pages.

To release, bump `version` in `pyproject.toml`, merge it to `main`, and push a
tag of the same version, such as `1.0.1`, on that commit. CI then builds and
tests it again, checks that the tag is the version and is on `main`, and
publishes the sdist and the wheel to PyPI through trusted publishing.
