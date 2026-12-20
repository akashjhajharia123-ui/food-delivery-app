from pydantic import BaseModel, EmailStr, Field


class RegisterRequest(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    accept_terms: bool = False
    marketing_opt_in: bool = False
    role: str = Field(pattern="^(customer|partner)$")
    phone: str | None = Field(default=None, max_length=24)


class LoginRequest(BaseModel):
    customer_only: bool = False
    email: EmailStr
    password: str


class CartItemInput(BaseModel):
    menu_item_id: str
    qty: int = Field(ge=1, le=50)
    choices: dict[str, str] = {}
    add_ons: list[str] = []
    note: str | None = Field(default=None, max_length=200)


class CartQtyInput(BaseModel):
    menu_item_id: str
    qty: int = Field(ge=0, le=50)  # 0 removes the line


class OrderInput(BaseModel):
    address_id: str | None = None
    address: dict | None = None
    payment_method: str = Field(pattern="^(cod|wallet)$")
    wallet_used_paise: int = Field(default=0, ge=0)
    tip_paise: int = Field(default=0, ge=0, le=100000)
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


class DecisionInput(BaseModel):
    action: str = Field(pattern="^(refund|reject|replacement)$")
    refund_paise: int = Field(default=0, ge=0)
    note: str = Field(default="", max_length=500)
