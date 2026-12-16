from pydantic import BaseModel, EmailStr, Field


class RegisterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    role: str = Field(pattern="^(customer|partner)$")
    phone: str | None = Field(default=None, max_length=24)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class CartItemInput(BaseModel):
    menu_item_id: str
    qty: int = Field(ge=1, le=50)
    choices: dict[str, str] = {}
    add_ons: list[str] = []
    note: str | None = Field(default=None, max_length=200)


class OrderInput(BaseModel):
    address_id: str | None = None
    address: dict | None = None
    payment_method: str = Field(pattern="^(cod|wallet)$")
    wallet_used_paise: int = Field(default=0, ge=0)
    tip_paise: int = Field(default=0, ge=0, le=100000)
    coupon_code: str | None = None
    instructions: str | None = Field(default=None, max_length=300)
    no_cutlery: bool = False


class StatusInput(BaseModel):
    prep_time_min: int = Field(default=30, ge=5, le=180)
    reason: str | None = Field(default=None, max_length=300)


class DeliveryInput(BaseModel):
    otp: str = Field(min_length=4, max_length=8)
    latitude: float
    longitude: float
    photo_base64: str | None = None


class DealInput(BaseModel):
    menu_item_id: str
    deal_price_paise: int = Field(ge=0)
    portions_total: int = Field(ge=1, le=10000)
    starts_at: str
    ends_at: str


class DecisionInput(BaseModel):
    action: str = Field(pattern="^(refund|reject|replacement)$")
    refund_paise: int = Field(default=0, ge=0)
    note: str = Field(default="", max_length=500)
