from fastapi import APIRouter

from app.core.database import DbConnection
from app.repositories import catalog
from app.schemas import Brand, Category, Pincode, Platform

router = APIRouter(tags=["catalog"])


@router.get("/platforms", response_model=list[Platform])
def list_platforms(conn: DbConnection):
    return catalog.list_platforms(conn)


@router.get("/categories", response_model=list[Category])
def list_categories(conn: DbConnection):
    return catalog.list_categories(conn)


@router.get("/brands", response_model=list[Brand])
def list_brands(conn: DbConnection):
    return catalog.list_brands(conn)


@router.get("/pincodes", response_model=list[Pincode])
def list_pincodes(conn: DbConnection):
    return catalog.list_pincodes(conn)
