"""orders: takes an order, asks payments to charge it, remembers the result.

Storage (step 5c):
- PGHOST set (in Kubernetes) → Postgres. Connection details come from the standard libpq
  environment variables (PGHOST, PGDATABASE, PGUSER, PGPASSWORD, PGSSLMODE), so no
  connection string with a password is ever built or logged.
- PGHOST not set (laptop, unit tests) → in memory, lost on restart.

Order flow: save the order as "pending" BEFORE charging, then record the result.
So a payment can never happen for an order we forgot (the old code charged first, saved second).
"""

import os
import uuid
from collections.abc import Iterator
from contextlib import asynccontextmanager
from typing import Protocol

import httpx
from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

# Where payments lives. Locally: http://localhost:8001. In Kubernetes: the Service name.
PAYMENTS_URL = os.environ.get("PAYMENTS_URL", "http://localhost:8001")


class OrderRequest(BaseModel):
    item: str = Field(min_length=1)
    amount: float = Field(gt=0)


class Order(BaseModel):
    id: str
    item: str
    amount: float
    payment_status: str  # pending → approved / declined / failed


class Store(Protocol):
    def add(self, order: Order) -> None: ...
    def set_status(self, order_id: str, status: str) -> None: ...
    def get(self, order_id: str) -> Order | None: ...
    def ready(self) -> bool: ...
    def close(self) -> None: ...


class MemoryStore:
    def __init__(self) -> None:
        self.orders: dict[str, Order] = {}

    def add(self, order: Order) -> None:
        self.orders[order.id] = order

    def set_status(self, order_id: str, status: str) -> None:
        self.orders[order_id] = self.orders[order_id].model_copy(update={"payment_status": status})

    def get(self, order_id: str) -> Order | None:
        return self.orders.get(order_id)

    def ready(self) -> bool:
        return True

    def close(self) -> None:
        pass


# Simple "migration": safe to run on every start. A real service would use Alembic.
SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    id             uuid PRIMARY KEY,
    item           text           NOT NULL,
    amount         numeric(12, 2) NOT NULL CHECK (amount > 0),
    payment_status text           NOT NULL,
    created_at     timestamptz    NOT NULL DEFAULT now()
)
"""


class PostgresStore:
    def __init__(self) -> None:
        # Imported here so laptop runs and unit tests don't need Postgres libraries loaded.
        from psycopg_pool import ConnectionPool

        # conninfo "" = take everything from the PG* environment variables.
        # check= tests each connection before handing it out, so after a failover
        # dead connections to the old primary are thrown away instead of failing a request.
        self.pool = ConnectionPool(
            "",
            min_size=1,
            max_size=5,
            open=False,
            check=ConnectionPool.check_connection,
            kwargs={"connect_timeout": 3, "application_name": "orders"},
        )
        self.pool.open(wait=False)

    def migrate(self) -> None:
        with self.pool.connection(timeout=10) as conn:
            conn.execute(SCHEMA)

    def add(self, order: Order) -> None:
        with self.pool.connection(timeout=5) as conn:
            conn.execute(
                "INSERT INTO orders (id, item, amount, payment_status) VALUES (%s, %s, %s, %s)",
                (order.id, order.item, order.amount, order.payment_status),
            )

    def set_status(self, order_id: str, status: str) -> None:
        with self.pool.connection(timeout=5) as conn:
            conn.execute("UPDATE orders SET payment_status = %s WHERE id = %s", (status, order_id))

    def get(self, order_id: str) -> Order | None:
        with self.pool.connection(timeout=5) as conn:
            row = conn.execute(
                "SELECT id::text, item, amount::float8, payment_status FROM orders WHERE id = %s",
                (order_id,),
            ).fetchone()
        if row is None:
            return None
        return Order(id=row[0], item=row[1], amount=row[2], payment_status=row[3])

    def ready(self) -> bool:
        try:
            with self.pool.connection(timeout=2) as conn:
                conn.execute("SELECT 1")
            return True
        except Exception:
            return False

    def close(self) -> None:
        self.pool.close()


def make_store() -> Store:
    if os.environ.get("PGHOST"):
        store = PostgresStore()
        store.migrate()
        return store
    return MemoryStore()


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.store = make_store()
    yield
    app.state.store.close()


app = FastAPI(title="orders", version="0.2.0", lifespan=lifespan)


def get_store() -> Store:
    return app.state.store


def payments_client() -> Iterator[httpx.Client]:
    """One HTTP client per request. Tests replace this with a fake payments."""
    with httpx.Client(base_url=PAYMENTS_URL, timeout=2.0) as client:
        yield client


@app.get("/healthz")
def healthz() -> dict:
    # Liveness: is the process alive? Deliberately does NOT check the database,
    # so a database failover never makes Kubernetes restart healthy pods.
    return {"status": "ok"}


@app.get("/readyz")
def readyz(store: Store = Depends(get_store)) -> dict:
    # Readiness: can this pod do its job right now? Needs the database.
    if not store.ready():
        raise HTTPException(status_code=503, detail="database unavailable")
    return {"status": "ready"}


@app.post("/orders", response_model=Order, status_code=201)
def create_order(
    req: OrderRequest,
    payments: httpx.Client = Depends(payments_client),
    store: Store = Depends(get_store),
) -> Order:
    order = Order(id=str(uuid.uuid4()), item=req.item, amount=req.amount, payment_status="pending")
    store.add(order)  # 1. remember it first
    try:
        r = payments.post("/payments", json={"order_id": order.id, "amount": req.amount})
        r.raise_for_status()
    except httpx.HTTPError:
        # payments is down or broken: record it and say so honestly instead of hanging or crashing.
        store.set_status(order.id, "failed")
        raise HTTPException(status_code=503, detail="payments service unavailable")
    status = r.json()["status"]
    store.set_status(order.id, status)  # 2. then record the result
    return order.model_copy(update={"payment_status": status})


@app.get("/orders/{order_id}", response_model=Order)
def get_order(order_id: str, store: Store = Depends(get_store)) -> Order:
    try:
        uuid.UUID(order_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="order not found")
    order = store.get(order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="order not found")
    return order
