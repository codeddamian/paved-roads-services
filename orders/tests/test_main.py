"""The same tests run against both stores.

- memory: always.
- postgres: only when PGHOST is set (CI starts a real Postgres; locally: skipped unless you run one).
"""

import os

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import MemoryStore, PostgresStore, app, payments_client


def fake_payments(handler):
    """Swap the real payments call for a fake one, so tests need no network."""

    def override():
        with httpx.Client(transport=httpx.MockTransport(handler), base_url="http://payments") as c:
            yield c

    app.dependency_overrides[payments_client] = override


@pytest.fixture(params=["memory", "postgres"])
def store(request):
    if request.param == "memory":
        s = MemoryStore()
    else:
        if not os.environ.get("PGHOST"):
            pytest.skip("PGHOST not set: no Postgres to test against")
        s = PostgresStore()
        s.migrate()
        with s.pool.connection() as conn:
            conn.execute("TRUNCATE orders")
    yield s
    s.close()


@pytest.fixture
def client(store):
    with TestClient(app) as c:  # runs startup (picks a store from the environment)…
        app.state.store.close()
        app.state.store = store  # …then we swap in the store under test
        yield c
    app.dependency_overrides.clear()


def approved(req):
    return httpx.Response(200, json={"order_id": "x", "status": "approved"})


def test_order_is_paid_and_stored(client):
    fake_payments(approved)
    r = client.post("/orders", json={"item": "book", "amount": 20})
    assert r.status_code == 201
    order = r.json()
    assert order["payment_status"] == "approved"
    assert client.get(f"/orders/{order['id']}").json() == order


def test_payments_down_gives_503_and_order_is_marked_failed(client, store):
    def boom(req):
        raise httpx.ConnectError("payments is down")

    fake_payments(boom)
    r = client.post("/orders", json={"item": "book", "amount": 20})
    assert r.status_code == 503
    # The order was saved before charging, so it is not lost: it is recorded as failed.
    if isinstance(store, MemoryStore):
        statuses = [o.payment_status for o in store.orders.values()]
    else:
        with store.pool.connection() as conn:
            statuses = [row[0] for row in conn.execute("SELECT payment_status FROM orders")]
    assert statuses == ["failed"]


def test_unknown_order_is_404(client):
    assert client.get("/orders/nope").status_code == 404
    assert client.get("/orders/00000000-0000-0000-0000-000000000000").status_code == 404


def test_amount_keeps_cents(client):
    fake_payments(approved)
    order = client.post("/orders", json={"item": "pen", "amount": 19.99}).json()
    assert client.get(f"/orders/{order['id']}").json()["amount"] == 19.99


def test_readyz(client):
    assert client.get("/readyz").status_code == 200
    assert client.get("/healthz").json() == {"status": "ok"}


def test_readyz_is_503_when_database_is_down(client):
    class DownStore(MemoryStore):
        def ready(self) -> bool:
            return False

    app.state.store = DownStore()
    assert client.get("/readyz").status_code == 503
    assert client.get("/healthz").status_code == 200  # liveness stays green: no restart loop
