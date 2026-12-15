"""Why a login check failed.

``is_logged_in()`` answers a bare ``False`` for several unrelated situations,
and only one of them is fixed by exporting new cookies. These tests pin which
message each of them produces, so a handshake failure can never again send
someone off to re-export a cookie jar that is perfectly fine.
"""

from __future__ import annotations

from types import SimpleNamespace

from twikit.errors import (
    AccountLocked,
    AccountSuspended,
    ClientTransactionError,
    Forbidden,
    InvalidSession,
    Unauthorized,
)

from xdld.client import check_session


class FakeV11:
    """The v1.1 part of the client: the call that carries the reason."""

    def __init__(self, exc=None, response=None):
        self.exc = exc
        self.response = response
        self.calls = 0

    async def settings(self):
        self.calls += 1
        if self.exc is not None:
            raise self.exc
        return self.response, None


class FakeClient:
    def __init__(self, logged_in=False, exc=None, response=None, user=None):
        self._logged_in = logged_in
        self.v11 = FakeV11(exc, response)
        self._user = user

    async def is_logged_in(self):
        return self._logged_in

    async def user(self):
        if isinstance(self._user, Exception):
            raise self._user
        return self._user


def _user():
    return SimpleNamespace(id="42", screen_name="me", name="Me")


async def test_handshake_failure_is_not_reported_as_bad_cookies():
    # What twifork 2.4.0 raised once X shipped the x-web app: the page no
    # longer carried the webpack manifest, so no transaction id could be
    # minted and X was never asked about the session at all.
    client = FakeClient(exc=ClientTransactionError(
        "Couldn't find the X-Client-Transaction-Id signer behind "
        "https://abs.twimg.com/x-web/entry-client-abc.js "
        "(the x-web app layout changed)."
    ))

    session = await check_session(client)

    assert session.logged_in is False
    assert "X-Client-Transaction-Id handshake failed" in session.detail
    assert "will not help" in session.detail
    assert "upgrade twifork" in session.detail
    assert "export a fresh cookie jar" not in session.detail
    # The reason X gave is kept, it says what actually changed.
    assert "x-web app layout changed" in session.detail


async def test_logged_out_shell_still_asks_for_fresh_cookies():
    client = FakeClient(exc=InvalidSession(
        "x.com returned the logged-out page shell (45123 bytes)."
    ))

    session = await check_session(client)

    assert session.logged_in is False
    assert session.detail == "cookies rejected by X - export a fresh cookie jar"


async def test_refused_session_still_asks_for_fresh_cookies():
    for exc in (Unauthorized("status: 401"), Forbidden("status: 403")):
        session = await check_session(FakeClient(exc=exc))
        assert session.logged_in is False
        assert "export a fresh cookie jar" in session.detail


async def test_restricted_account_is_not_blamed_on_the_cookies():
    for exc in (AccountLocked("locked"), AccountSuspended("suspended")):
        session = await check_session(FakeClient(exc=exc))
        assert session.logged_in is False
        assert "restricted" in session.detail
        assert "export a fresh cookie jar" not in session.detail


async def test_unknown_failure_keeps_the_exception():
    session = await check_session(FakeClient(exc=RuntimeError("boom")))

    assert session.logged_in is False
    assert "RuntimeError: boom" in session.detail


async def test_contradicting_answers_are_reported_as_such():
    client = FakeClient(response={"screen_name": "me"})

    session = await check_session(client)

    assert session.logged_in is False
    assert "just retry" in session.detail


async def test_a_working_session_is_never_asked_twice():
    client = FakeClient(logged_in=True, user=_user())

    session = await check_session(client)

    assert session.logged_in is True
    assert session.screen_name == "me"
    assert session.detail == "ok"
    # The diagnosis only runs when the session was refused.
    assert client.v11.calls == 0


async def test_an_exception_from_the_login_check_is_kept():
    class Boom(FakeClient):
        async def is_logged_in(self):
            raise RuntimeError("proxy exploded")

    session = await check_session(Boom(), retries=1)

    assert session.logged_in is False
    assert session.detail == "RuntimeError: proxy exploded"
