import os
import secrets
import logging
from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from FunPayAPI import Account

logging.basicConfig(level=logging.WARNING)
app = FastAPI(title="GoldDesk")
app.mount("/static", StaticFiles(directory="static"), name="static")

# Session IDs are opaque and only the server keeps the corresponding golden_key.
# Sessions live in RAM and are cleared on restart; credentials are never written to disk.
SESSIONS: dict[str, Account] = {}
COOKIE_NAME = "golddesk_session"

class LoginPayload(BaseModel):
    golden_key: str = Field(min_length=8, max_length=512)

@app.get("/")
async def home():
    return FileResponse("static/index.html")

@app.get("/api/health")
async def health():
    return {"ok": True, "service": "GoldDesk"}

@app.post("/api/login")
async def login(payload: LoginPayload, response: Response):
    key = payload.golden_key.strip()
    if not key:
        raise HTTPException(status_code=400, detail="Введите golden_key")
    try:
        account = Account(key).get()
        if not getattr(account, "username", None):
            raise ValueError("FunPay не вернул профиль")
    except Exception:
        # Never log or return the submitted credential.
        raise HTTPException(status_code=401, detail="Не удалось войти. Проверьте ключ и попробуйте ещё раз.")
    session_id = secrets.token_urlsafe(32)
    SESSIONS[session_id] = account
    response.set_cookie(
        COOKIE_NAME, session_id, httponly=True, secure=True,
        samesite="strict", max_age=43200, path="/"
    )
    return {"ok": True, "username": account.username}

def get_account(request: Request) -> Account:
    session_id = request.cookies.get(COOKIE_NAME)
    account = SESSIONS.get(session_id or "")
    if account is None:
        raise HTTPException(status_code=401, detail="Требуется авторизация")
    return account

@app.get("/api/me")
async def me(request: Request):
    account = get_account(request)
    currency = getattr(account, "currency", None)
    currency_value = getattr(currency, "value", None) or (str(currency) if currency else "—")
    return {
        "username": account.username,
        "balance": getattr(account, "total_balance", None),
        "currency": currency_value,
        "active_sales": getattr(account, "active_sales", 0) or 0,
        "active_purchases": getattr(account, "active_purchases", 0) or 0,
        "account_id": getattr(account, "id", None),
    }

@app.post("/api/logout")
async def logout(request: Request, response: Response):
    session_id = request.cookies.get(COOKIE_NAME)
    if session_id:
        SESSIONS.pop(session_id, None)
    response.delete_cookie(COOKIE_NAME, path="/", secure=True, httponly=True, samesite="strict")
    return {"ok": True}
