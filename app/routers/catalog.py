from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.core.database import DbConnection
from app.repositories import catalog
from app.schemas import Brand, Category, Pincode, Platform

router = APIRouter(tags=["catalog"])


@router.get("/platforms", response_model=list[Platform])
def list_platforms(conn: DbConnection):
    return catalog.list_platforms(conn)


@router.get("/platforms/{platform_id}/categories", response_model=list[Category])
def list_platform_categories(
    platform_id: Annotated[int, Path(ge=1)],
    conn: DbConnection,
):
    return catalog.list_categories(conn, platform_id=platform_id)


@router.get("/categories", response_model=list[Category])
def list_categories(
    conn: DbConnection,
    platform_id: Annotated[int | None, Query(ge=1)] = None,
):
    return catalog.list_categories(conn, platform_id=platform_id)


@router.get("/brands", response_model=list[Brand])
def list_brands(
    conn: DbConnection,
    category_id: Annotated[list[Annotated[int, Query(ge=1)]] | None, Query()] = None,
):
    return catalog.list_brands(conn, category_ids=category_id)


@router.get("/pincodes", response_model=list[Pincode])
def list_pincodes(conn: DbConnection):
    return catalog.list_pincodes(conn)
