from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, status
from psycopg.errors import ForeignKeyViolation

from app.core.database import DbConnection
from app.core.security import CurrentUser
from app.repositories import account
from app.schemas import Address, AddressSave, Alert, AlertCreate, AlertUpdate, Order

router = APIRouter(tags=["account"])


@router.get("/orders", response_model=list[Order])
def list_orders(
    user: CurrentUser, conn: DbConnection, limit: Annotated[int, Query(ge=1, le=200)] = 100
):
    return account.list_orders(conn, user["user_id"], limit)


@router.get("/addresses", response_model=list[Address])
def list_addresses(user: CurrentUser, conn: DbConnection):
    return account.list_addresses(conn, user["user_id"])


@router.post("/addresses", response_model=Address, status_code=status.HTTP_201_CREATED)
def create_address(body: AddressSave, user: CurrentUser, conn: DbConnection):
    return _save_address(conn, user["user_id"], body)


@router.put("/addresses/{address_id}", response_model=Address)
def update_address(
    address_id: Annotated[int, Path(ge=1, le=2**63 - 1)],
    body: AddressSave,
    user: CurrentUser,
    conn: DbConnection,
):
    return _save_address(conn, user["user_id"], body, address_id)


def _save_address(conn, user_id: int, body: AddressSave, address_id: int | None = None) -> dict:
    try:
        address = account.save_address(conn, user_id, address_id=address_id, **body.model_dump())
    except ForeignKeyViolation:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown pincode.") from None
    if address is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Address not found.")
    return address


@router.get("/alerts", response_model=list[Alert])
def list_alerts(user: CurrentUser, conn: DbConnection):
    return account.list_alerts(conn, user["user_id"])


@router.post("/alerts", response_model=Alert, status_code=status.HTTP_201_CREATED)
def create_alert(body: AlertCreate, user: CurrentUser, conn: DbConnection):
    alert = account.create_price_alert(
        conn, user["user_id"], body.listing_id, body.pincode_id, body.target_price
    )
    if alert is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "This product is not sold at the selected pincode."
        )
    return alert


@router.patch("/alerts/{alert_id}", response_model=Alert)
def update_alert(
    alert_id: Annotated[int, Path(ge=1, le=2**63 - 1)],
    body: AlertUpdate,
    user: CurrentUser,
    conn: DbConnection,
):
    alert = account.set_alert_active(conn, user["user_id"], alert_id, body.is_active)
    if alert is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Alert not found.")
    return alert
