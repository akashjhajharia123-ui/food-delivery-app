from datetime import date, datetime
from bson import ObjectId


def document(value):
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, list):
        return [document(x) for x in value]
    if isinstance(value, dict):
        return {k: document(v) for k, v in value.items() if k not in {"password_reset", "admin_login_otp", "password_hash", "token_hash", "code_hash", "delivery_otp_hash"}}
    return value
