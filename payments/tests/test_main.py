from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_endpoints():
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/readyz").json() == {"status": "ready"}


def test_small_payment_is_approved():
    r = client.post("/payments", json={"order_id": "o-1", "amount": 25.0})
    assert r.status_code == 200
    assert r.json() == {"order_id": "o-1", "status": "approved"}


def test_large_payment_is_declined():
    r = client.post("/payments", json={"order_id": "o-2", "amount": 5000.0})
    assert r.json()["status"] == "declined"


def test_bad_input_is_rejected():
    r = client.post("/payments", json={"order_id": "o-3", "amount": -1})
    assert r.status_code == 422
