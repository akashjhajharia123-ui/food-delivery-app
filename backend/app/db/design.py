"""Document shapes shared by the local database and the schema explorer."""
def kind(name, **constraints):
    return {"bsonType": name, **constraints}


def obj(required, **fields):
    return kind("object", required=required.split(), properties=fields)


def array(item, **constraints):
    return kind("array", items=item, **constraints)


def enum(*values):
    return {"enum": list(values)}


ID = kind("objectId")
DATE = kind("date")
STR = kind("string")
NAME = kind("string", minLength=1)
BOOL = kind("bool")
MONEY = kind(["int", "long"], minimum=0)
IDS = array(ID)
POINT = obj("type coordinates", type=enum("Point"), coordinates=array(kind(["double", "int", "long"]), minItems=2, maxItems=2))
ADDRESS = obj("line location", line=NAME, label=STR, landmark=STR, location=POINT)
PAY_RATE = obj("base_paise per_km_paise", base_paise=MONEY, per_km_paise=MONEY)
STATUS = enum("placed", "accepted", "preparing", "ready", "picked_up", "delivered", "cancelled")
EXTRA = obj("name extra_paise", name=NAME, extra_paise=MONEY)
OPTIONS = array(obj("name required choices", name=NAME, required_flag=BOOL, choices=array(EXTRA)))
OPTIONS["items"]["properties"]["required"] = OPTIONS["items"]["properties"].pop("required_flag")
LINE = obj("qty menu_item_id", menu_item_id=ID, qty=kind("int", minimum=1), choices=kind("object"), add_ons=array(STR), note=STR)
MEAL = obj("name restaurant_name", name=NAME, restaurant_name=NAME, menu_item_id=ID)
SNAPSHOT = {**LINE, "required": ["qty","menu_item_id","name","price_paise","line_total_paise","meals"],
            "properties": {**LINE["properties"], "name": NAME, "price_paise": MONEY,
                           "line_total_paise": MONEY, "meals": array(MEAL, minItems=1)}}
PAYMENT = obj("method wallet_used_paise to_collect_paise", method=enum("wallet","cod"), wallet_used_paise=MONEY, to_collect_paise=MONEY, status=STR)
PAYMENT["oneOf"] = [{"properties":{"method":enum("wallet"),"to_collect_paise":enum(0)}},
                    {"properties":{"method":enum("cod"),"wallet_used_paise":enum(0)}}]
BILL = obj("total_paise items_paise", total_paise=MONEY, items_paise=MONEY, packaging_paise=MONEY, delivery_fee_paise=MONEY, platform_fee_paise=MONEY, gst_paise=MONEY)
PARTNER = obj("online", online=BOOL, vehicle=obj("type number",type=NAME,number=NAME), documents_file_ids=IDS,
              date_of_birth=kind("string", pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"), vehicle_available=BOOL,
              last_location=POINT, rejection_reason=STR, cash_in_hand_paise=MONEY)
SHAPES = {
    "otp_codes": obj("phone purpose verification_id otp_hash attempts expires_at delete_at",
                     phone=NAME, purpose=enum("mobile_login"), verification_id=NAME, otp_hash=NAME,
                     attempts=MONEY, blocked_until=DATE, expires_at=DATE, delete_at=DATE),
    "rate_limits": obj("_id delete_at", _id=NAME, delete_at=DATE, sends=array(DATE),
                       failures=array(DATE), outcome=kind("object"), fingerprint=NAME),
    "users": obj("role status", name=NAME, email=NAME, password_hash=NAME,
                 role=enum("customer","partner","admin"), status=enum("active","pending","rejected","blocked"),
                 phone=kind(["string","null"]), phone_verified_at=DATE, addresses=array(ADDRESS,maxItems=10), favourite_meal_ids=IDS,
                 recent_searches=array(obj("q at",q=NAME,at=DATE),maxItems=5), wallet_balance_paise=MONEY,
                 admin_login_otp=obj("code_hash expires_at attempts", code_hash=NAME, expires_at=DATE, attempts=MONEY),
                 partner=PARTNER, token_version=MONEY, failed_logins=MONEY, locked_until=kind(["date","null"]), block_reason=STR),
    "menu_items":obj("name restaurant_name category_ids price_paise food_type in_stock",name=NAME,restaurant_name=NAME,category_ids=IDS,
                     cuisine_id=ID,price_paise=kind(["int","long"],minimum=1),food_type=enum("veg","egg","non_veg"),
                     in_stock=BOOL,deleted=BOOL,description=STR,photo_file_id=ID,option_groups=OPTIONS,add_ons=array(EXTRA)),
    "cuisines":obj("name",name=NAME,hidden=BOOL),
    "categories":obj("name",name=NAME,order=MONEY,hidden=BOOL,image_file_id=ID),
    "carts":obj("items",user_id=ID,guest_id=NAME,items=array(LINE)),
    "orders":obj("order_no customer_id items bill payment status pickup_address address status_history",
                 order_no=NAME, customer_id=ID, partner_id=kind(["objectId","null"]),items=array(SNAPSHOT,minItems=1),
                 pickup_address=ADDRESS,address=ADDRESS,instructions=STR,bill=BILL,payment=PAYMENT,status=STATUS,
                 status_history=array(obj("status at",status=STATUS,at=DATE,by_user_id=ID,event=STR)),
                 prep_time_min=MONEY,accept_by=DATE,cancel_reason=STR,quoted_earnings_paise=MONEY,quoted_rates=PAY_RATE,
                 delivery_otp_hash=STR,otp_attempts=MONEY,otp_locked=BOOL,proof_photo_id=ID,delivery_location=POINT,cash_confirmed_at=DATE),
    "wallet_transactions":obj("user_id type amount_paise reason balance_after_paise idempotency_key", user_id=ID,type=enum("credit","debit"),
                 amount_paise=MONEY,reason=enum("refund","order_payment","admin_adjust"),balance_after_paise=MONEY,idempotency_key=NAME,order_id=ID,by_admin_id=ID,note=STR),
    "cash_ledger":obj("partner_id type amount_paise balance_after_paise",partner_id=ID,type=enum("collect","deposit"),amount_paise=MONEY,
                 balance_after_paise=MONEY,order_id=ID,deposit_ref=STR,status=enum("pending","mismatch","confirmed"),mismatch_reason=STR,confirmed_by=kind(["objectId","null"])),
    "partner_earnings":obj("partner_id order_id base_paise distance_paise total_paise",partner_id=ID,order_id=ID,base_paise=MONEY,distance_paise=MONEY,total_paise=MONEY),
    "complaints":obj("ticket_no order_id raised_by type status",ticket_no=NAME,order_id=ID,raised_by=ID,raised_by_role=enum("customer","partner"),
                 type=NAME,status=enum("open","solved","rejected"),description=STR,photo_file_ids=IDS,resolution=STR,decided_by=ID),
    "notifications":obj("user_id type title body read",user_id=ID,type=NAME,title=NAME,body=STR,read=BOOL,order_id=ID,link=STR),
    "fake_outbox":obj("channel to body",channel=enum("email","sms"),to=NAME,body=NAME,subject=STR,user_id=ID),
    "settings":obj("_id",_id=enum("platform"),default_pickup_address=ADDRESS,fees=obj("platform_paise",platform_paise=MONEY,packaging_paise=MONEY,delivery_per_km_paise=MONEY,min_delivery_paise=MONEY),
                   partner_rates=PAY_RATE,partner_cash_limit_paise=MONEY,order_timeout_min=MONEY,otp_radius_m=MONEY,complaint_window_hrs=MONEY),
    "audit_logs":obj("actor_id action target",actor_id=ID,action=NAME,target=kind("object"),before=kind(["object","null"]),after=kind(["object","null"]),reason=STR),
    "data_requests":obj("user_id type status due_at",user_id=ID,type=enum("delete"),status=enum("pending","in_review","completed","rejected"),due_at=DATE),
    "files":obj("filename contentType length metadata",filename=NAME,contentType=NAME,length=MONEY,metadata=obj("kind owner_id private",kind=enum("meal_photo","category_image","partner_document","delivery_photo","complaint_photo"),owner_id=ID,private=BOOL),gridfs_id=ID),
}
SHAPES["users"]["properties"]["password_reset"] = obj("token_hash expires_at", token_hash=NAME, expires_at=DATE)
menu = SHAPES["menu_items"]
menu["properties"].update(item_type=enum("meal", "combo"), item_ids=array(ID, minItems=1))
menu["oneOf"] = [
    {"properties": {"item_type": enum("meal")}, "not": {"required": ["item_ids"]}},
    {"required": ["item_type", "item_ids"], "properties": {"item_type": enum("combo")}},
]
rating = obj("stars", stars=kind("int", minimum=1, maximum=5), text=STR, hidden=BOOL, hide_reason=STR, created_at=DATE)
SHAPES["orders"]["properties"].update(food_review=rating, partner_review=rating)
SHAPES["complaints"]["properties"]["decision"] = obj(
    "action by at", action=enum("refund","reject","replacement"), refund_paise=MONEY, by=ID, at=DATE, note=STR)
SHAPES["notifications"]["properties"].update(alert_status=enum("open","handled"), cash_entry_id=ID)
# Only customers may register without email credentials.
SHAPES["users"]["allOf"] = [
    {"oneOf": [
        {"required": ["name", "email", "password_hash"]},
        {"required": ["phone", "phone_verified_at"],
         "properties": {"role": enum("customer"), "phone": NAME},
         "not": {"anyOf": [{"required": ["email"]}, {"required": ["password_hash"]}]}},
    ]},
    {"anyOf": [
        {"not": {"required": ["phone_verified_at"]}},
        {"required": ["phone"], "properties": {"phone": NAME}},
    ]},
]
SHAPES["users"]["oneOf"] = [
    {"properties": {"role": enum("admin")}},
    {"properties": {"role": enum("customer", "partner")}, "not": {"required": ["admin_login_otp"]}},
]
SHAPES["carts"]["oneOf"] = [{"required":["user_id"]},{"required":["guest_id"]}]
for shape in SHAPES.values():
    shape["properties"].setdefault("_id", ID)
    shape["properties"].update(created_at=DATE, updated_at=DATE)
    shape["required"].extend(["created_at","updated_at"])
