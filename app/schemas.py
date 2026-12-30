from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field, field_validator


class LoginRequest(BaseModel):
    # EmailStr is not used because it rejects reserved domains such as
    # example.test, which all seeded users have.
    email: str = Field(max_length=254, pattern=r"^\s*[^@\s]+@[^@\s]+\.[^@\s]+\s*$")

    @field_validator("email")
    @classmethod
    def normalize(cls, value: str) -> str:
        return value.strip().lower()


class User(BaseModel):
    user_id: int
    name: str | None
    email: str
    default_pincode_id: int | None


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: User


class Platform(BaseModel):
    platform_id: int
    platform_name: str
    platform_type: str | None
    product_count: int


class Category(BaseModel):
    category_id: int
    category_name: str
    product_count: int


class Pincode(BaseModel):
    pincode_id: int
    pincode: str
    city_name: str | None


class Offer(BaseModel):
    listing_id: int
    platform_id: int
    platform_name: str
    price: float | None
    availability: str
    observed_at: datetime | None
    product_url: str | None
    image_url: str | None


class Product(BaseModel):
    product_id: int
    product_name: str
    brand_name: str | None
    category_name: str | None
    quantity: float | None
    unit_name: str | None
    best_price: float | None
    highest_price: float | None
    available_count: int
    offers: list[Offer]


class ProductPage(BaseModel):
    items: list[Product]
    total: int
    page: int
    page_size: int


class ProductSort(StrEnum):
    NAME = "name"
    PRICE_ASC = "price_asc"
    PRICE_DESC = "price_desc"
    SAVINGS = "savings"
