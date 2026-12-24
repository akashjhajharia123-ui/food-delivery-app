"""Bitezy API entry point: `uvicorn app.main:app`."""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.responses import install_error_handlers
from app.db import mongo
from app.routers import router
from app.otp import otp_router
from app.admin_portal import portal
from app.admin_operations import ops
from app.admin_media import media
from app.customer_app import customer_app
from app.partner_application import application


@asynccontextmanager
async def lifespan(_: FastAPI):
    await mongo.connect()
    yield
    await mongo.close()


app = FastAPI(title="Bitezy API", version="0.1.0", lifespan=lifespan)

# Only our own frontend may call the API from a browser, with cookies.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "Idempotency-Key"],
)
install_error_handlers(app)
app.include_router(otp_router, prefix="/api/v1")
app.include_router(router, prefix="/api/v1")
app.include_router(portal, prefix="/api/v1")
app.include_router(ops, prefix="/api/v1")
app.include_router(media, prefix="/api/v1")
app.include_router(customer_app, prefix="/api/v1")
app.include_router(application, prefix="/api/v1")
