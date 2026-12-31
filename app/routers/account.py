from datetime import datetime, timezone
from typing import Annotated
import uuid

from fastapi import APIRouter, BackgroundTasks, HTTPException, Path, Query, status
from psycopg.errors import ForeignKeyViolation

from app.core.config import get_settings
from app.core.database import DbConnection
from app.core.security import CurrentUser
from app.repositories import account
from app.routers.events import _post_to_connect
from app.schemas import (
    Address,
    AddressSave,
    Alert,
    AlertCreate,
    AlertUpdate,
    BatchOrderCreate,
    Order,
    OrderCreate,
    ShoppingListCreate,
    ShoppingListItemUpdate,
    ShoppingListOut,
)

router = APIRouter(tags=["account"])


@router.get("/orders", response_model=list[Order])
def list_orders(
    user: CurrentUser, conn: DbConnection, limit: Annotated[int, Query(ge=1, le=200)] = 100
):
    return account.list_orders(conn, user["user_id"], limit)


@router.post("/orders", response_model=Order, status_code=status.HTTP_201_CREATED)
def create_order(
    body: OrderCreate,
    user: CurrentUser,
    conn: DbConnection,
    background_tasks: BackgroundTasks,
):
    order = account.create_order(
        conn, user["user_id"], body.listing_id, body.pincode_id, body.quantity
    )
    if order is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "This product listing is not available at the selected pincode.",
        )
    connect_url = get_settings().user_events_connect_url.strip()
    if connect_url:
        background_tasks.add_task(
            _post_to_connect,
            connect_url,
            {
                "event_id": str(uuid.uuid4()),
                "user_id": int(user["user_id"]),
                "event_type": "ORDER_CONFIRMED",
                "listing_id": body.listing_id,
                "search_query": None,
                "quantity": body.quantity,
                "event_timestamp": datetime.now(timezone.utc).isoformat(),
            },
        )
    return order


@router.post("/orders/batch", response_model=list[Order], status_code=status.HTTP_201_CREATED)
def create_batch_orders(
    body: BatchOrderCreate,
    user: CurrentUser,
    conn: DbConnection,
    background_tasks: BackgroundTasks,
):
    orders = account.create_batch_orders(
        conn,
        user["user_id"],
        body.pincode_id,
        [it.model_dump() for it in body.items],
    )
    if not orders:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "None of the selected items are available at this pincode.",
        )
    connect_url = get_settings().user_events_connect_url.strip()
    if connect_url:
        for it in body.items:
            background_tasks.add_task(
                _post_to_connect,
                connect_url,
                {
                    "event_id": str(uuid.uuid4()),
                    "user_id": int(user["user_id"]),
                    "event_type": "ORDER_CONFIRMED",
                    "listing_id": it.listing_id,
                    "search_query": None,
                    "quantity": it.quantity,
                    "event_timestamp": datetime.now(timezone.utc).isoformat(),
                },
            )
    return orders


@router.get("/shopping-lists", response_model=list[ShoppingListOut])
def list_shopping_lists(user: CurrentUser, conn: DbConnection):
    return account.list_shopping_lists(conn, user["user_id"])


@router.post("/shopping-lists", response_model=ShoppingListOut, status_code=status.HTTP_201_CREATED)
def create_shopping_list(body: ShoppingListCreate, user: CurrentUser, conn: DbConnection):
    return account.create_shopping_list(conn, user["user_id"], body.list_name)


@router.put("/shopping-lists/{list_id}/items", response_model=ShoppingListOut)
def update_shopping_list_item(
    list_id: Annotated[int, Path(ge=1, le=2**63 - 1)],
    body: ShoppingListItemUpdate,
    user: CurrentUser,
    conn: DbConnection,
):
    updated = account.set_shopping_list_item(
        conn, user["user_id"], list_id, body.product_id, body.quantity
    )
    if updated is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Shopping list not found.")
    return updated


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
