from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, status

from app.core.database import DbConnection
from app.repositories import iceberg_history, products
from app.schemas import Product, ProductPage, ProductSort

MAX_ID = 2**63 - 1

PincodeId = Annotated[int, Query(ge=1, le=MAX_ID, description="Prices differ by pincode")]
IdFilter = Annotated[list[Annotated[int, Query(ge=1, le=MAX_ID)]] | None, Query()]
PriceFilter = Annotated[float | None, Query(ge=0, le=1_000_000)]

router = APIRouter(prefix="/products", tags=["products"])


@router.get("", response_model=ProductPage)
def list_products(
    conn: DbConnection,
    pincode_id: PincodeId,
    search: Annotated[str | None, Query(max_length=100, pattern=r"^[^\x00]*$")] = None,
    platform_id: IdFilter = None,
    category_id: IdFilter = None,
    brand_id: IdFilter = None,
    product_id: IdFilter = None,
    min_price: PriceFilter = None,
    max_price: PriceFilter = None,
    in_stock: bool = False,
    sort: ProductSort = ProductSort.NAME,
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 24,
    offset: Annotated[int | None, Query(ge=0, le=10_000_000)] = None,
):
    items, total = products.list_products(
        conn,
        pincode_id=pincode_id,
        search=search,
        platform_ids=platform_id,
        category_ids=category_id,
        brand_ids=brand_id,
        product_ids=product_id,
        min_price=min_price,
        max_price=max_price,
        in_stock=in_stock,
        sort=sort,
        page=page,
        page_size=page_size,
        offset=offset,
    )
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.get("/{product_id}", response_model=Product)
def get_product(
    product_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    pincode_id: PincodeId,
    conn: DbConnection,
):
    product = products.get_product(conn, product_id, pincode_id)
    if product is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Product not found.")
    return product


@router.get("/{product_id}/price-history")
def get_product_price_history(
    product_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    pincode_id: PincodeId,
    conn: DbConnection,
    days: Annotated[int, Query(ge=1, le=365)] = 30,
):
    return iceberg_history.get_product_price_history(conn, product_id, pincode_id, days)


@router.get("/{product_id}/suggestions")
def get_product_suggestions(
    product_id: Annotated[int, Path(ge=1, le=MAX_ID)],
    pincode_id: PincodeId,
    conn: DbConnection,
    limit: Annotated[int, Query(ge=1, le=24)] = 8,
):
    return products.get_product_suggestions(conn, product_id, pincode_id, limit)
