"""orders: takes an order, asks payments to charge it, remembers the result.

Storage is in memory for now (step 5a). Step 5c swaps it for Postgres.
"""

import os
import uuid
from collections.abc import Iterator

import httpx
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

# Where payments lives. Locally: http://localhost:8001. In Kubernetes: the Service name.
PAYMENTS_URL = os.environ.get("PAYMENTS_URL", "http://localhost:8001")

app = FastAPI(title="orders", version="0.1.0")

# order_id -> order. Lost on restart; fine for 5a.
ORDERS: dict[str, dict] = {}


class OrderRequest(BaseModel):
    item: str = Field(min_length=1)
    amount: float = Field(gt=0)


class Order(BaseModel):
    id: str
    item: str
    amount: float
    payment_status: str


def payments_client() -> Iterator[httpx.Client]:
    """One HTTP client per request. Tests replace this with a fake payments."""
    with httpx.Client(base_url=PAYMENTS_URL, timeout=2.0) as client:
        yield client


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok"}


@app.get("/readyz")
def readyz() -> dict:
    return {"status": "ready"}


@app.post("/orders", response_model=Order, status_code=201)
def create_order(req: OrderRequest, payments: httpx.Client = Depends(payments_client)) -> Order:
    order_id = str(uuid.uuid4())
    try:
        r = payments.post("/payments", json={"order_id": order_id, "amount": req.amount})
        r.raise_for_status()
    except httpx.HTTPError:
        # payments is down or broken: say so honestly instead of hanging or crashing.
        raise HTTPException(status_code=503, detail="payments service unavailable")
    order = Order(id=order_id, item=req.item, amount=req.amount, payment_status=r.json()["status"])
    ORDERS[order_id] = order.model_dump()
    return order


@app.get("/orders/{order_id}", response_model=Order)
def get_order(order_id: str) -> Order:
    if order_id not in ORDERS:
        raise HTTPException(status_code=404, detail="order not found")
    return Order(**ORDERS[order_id])
