# Copyright (c) 2026 Nathan Zilora
# SPDX-License-Identifier: MIT

import pytest

from tests.fakes import FakeMailServer


@pytest.fixture
def server() -> FakeMailServer:
    """Give each test a fresh fake server: the usual mailboxes, and no mail yet."""
    return FakeMailServer()
