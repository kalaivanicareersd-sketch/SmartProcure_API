from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator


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


class Brand(BaseModel):
    brand_id: int
    brand_name: str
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


class ProductVariant(BaseModel):
    product_id: int
    quantity: float | None
    unit_name: str | None
    best_price: float | None
    highest_price: float | None
    average_price: float | None
    available_count: int
    offers: list[Offer]


class Product(BaseModel):
    product_id: int
    product_name: str
    brand_name: str | None
    category_name: str | None
    quantity: float | None
    unit_name: str | None
    best_price: float | None
    highest_price: float | None
    average_price: float | None
    available_count: int
    offers: list[Offer]
    variants: list[ProductVariant] = []


class ProductPage(BaseModel):
    items: list[Product]
    total: int
    page: int
    page_size: int


class OrderItem(BaseModel):
    product_id: int
    product_name: str
    brand_name: str | None
    pack_quantity: float | None
    unit_name: str | None
    units: float | None
    unit_price: float | None


class Order(BaseModel):
    order_id: int
    ordered_at: datetime | None
    platform_id: int | None
    platform_name: str | None
    status: str | None
    total_amount: float | None
    items: list[OrderItem]


class OrderCreate(BaseModel):
    listing_id: int = Field(ge=1, le=2**63 - 1)
    pincode_id: int = Field(ge=1, le=2**63 - 1)
    quantity: float = Field(default=1, gt=0, le=100)


class BatchOrderItem(BaseModel):
    listing_id: int = Field(ge=1, le=2**63 - 1)
    quantity: float = Field(default=1, gt=0, le=100)


class BatchOrderCreate(BaseModel):
    pincode_id: int = Field(ge=1, le=2**63 - 1)
    items: list[BatchOrderItem] = Field(min_length=1, max_length=100)


class ShoppingListItemOut(BaseModel):
    product_id: int
    quantity: float


class ShoppingListOut(BaseModel):
    list_id: int
    list_name: str
    created_at: datetime | None
    items: list[ShoppingListItemOut]


class ShoppingListCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    list_name: str = Field(min_length=1, max_length=120)


class ShoppingListItemUpdate(BaseModel):
    product_id: int = Field(ge=1, le=2**63 - 1)
    quantity: float = Field(ge=0, le=1000)


class Address(BaseModel):
    address_id: int
    address_line: str | None
    landmark: str | None
    pincode_id: int | None
    pincode: str | None
    city_name: str | None
    is_default: bool


class AddressSave(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    pincode_id: int = Field(ge=1, le=2**63 - 1)
    address_line: str = Field(min_length=3, max_length=300)
    landmark: str | None = Field(default=None, max_length=200)
    is_default: bool = False


class Alert(BaseModel):
    alert_id: int
    alert_type: str | None
    listing_id: int
    pincode_id: int | None
    pincode: str | None
    target_price: float | None
    is_active: bool
    product_id: int
    product_name: str
    brand_name: str | None
    quantity: float | None
    unit_name: str | None
    platform_id: int
    platform_name: str
    current_price: float | None
    availability: str


class AlertCreate(BaseModel):
    listing_id: int = Field(ge=1, le=2**63 - 1)
    pincode_id: int = Field(ge=1, le=2**63 - 1)
    target_price: float = Field(gt=0, le=1_000_000)


class AlertUpdate(BaseModel):
    is_active: bool


class ProductSort(StrEnum):
    NAME = "name"
    PRICE_ASC = "price_asc"
    PRICE_DESC = "price_desc"
    SAVINGS = "savings"
