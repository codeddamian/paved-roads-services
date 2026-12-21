"""payments: approves or declines a payment. Deliberately tiny; the platform is the point."""

from fastapi import FastAPI
from pydantic import BaseModel, Field

# Fake business rule so we can show both outcomes in a demo.
APPROVAL_LIMIT = 1000.0

app = FastAPI(title="payments", version="0.1.0")


class PaymentRequest(BaseModel):
    order_id: str = Field(min_length=1)
    amount: float = Field(gt=0)


class PaymentResult(BaseModel):
    order_id: str
    status: str  # "approved" or "declined"


@app.get("/healthz")
def healthz() -> dict:
    """Liveness: the process is up. Kubernetes restarts the pod if this fails."""
    return {"status": "ok"}


@app.get("/readyz")
def readyz() -> dict:
    """Readiness: ready to take traffic. Nothing to wait for (no database)."""
    return {"status": "ready"}


@app.post("/payments", response_model=PaymentResult)
def create_payment(req: PaymentRequest) -> PaymentResult:
    status = "approved" if req.amount <= APPROVAL_LIMIT else "declined"
    return PaymentResult(order_id=req.order_id, status=status)
