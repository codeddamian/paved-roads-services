import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import ORDERS, app, payments_client


def fake_payments(handler):
    """Swap the real payments call for a fake one, so tests need no network."""

    def override():
        with httpx.Client(transport=httpx.MockTransport(handler), base_url="http://payments") as c:
            yield c

    app.dependency_overrides[payments_client] = override


@pytest.fixture(autouse=True)
def clean():
    ORDERS.clear()
    yield
    app.dependency_overrides.clear()


client = TestClient(app)


def test_order_is_paid_and_stored():
    fake_payments(lambda req: httpx.Response(200, json={"order_id": "x", "status": "approved"}))
    r = client.post("/orders", json={"item": "book", "amount": 20})
    assert r.status_code == 201
    order = r.json()
    assert order["payment_status"] == "approved"
    assert client.get(f"/orders/{order['id']}").json() == order


def test_payments_down_gives_503():
    def boom(req):
        raise httpx.ConnectError("payments is down")

    fake_payments(boom)
    r = client.post("/orders", json={"item": "book", "amount": 20})
    assert r.status_code == 503
    assert ORDERS == {}


def test_unknown_order_is_404():
    assert client.get("/orders/nope").status_code == 404
