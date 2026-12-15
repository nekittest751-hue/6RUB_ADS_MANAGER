import os, secrets, logging
from datetime import datetime
from typing import Any
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from FunPayAPI import Account, types

logging.basicConfig(level=logging.WARNING)
app = FastAPI(title="GoldDesk")
app.mount("/static", StaticFiles(directory="static"), name="static")
SESSIONS: dict[str, Account] = {}
COOKIE_NAME = "golddesk_session"

class LoginPayload(BaseModel):
    golden_key: str = Field(min_length=8, max_length=512)
class MessagePayload(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
class LotUpdatePayload(BaseModel):
    title_ru: str = Field(max_length=200)
    description_ru: str = Field(max_length=10000)
    price: float = Field(gt=0, le=10000000)
    amount: int = Field(ge=0, le=1000000)
    active: bool = True

@app.get("/")
async def home(): return FileResponse("static/index.html")
@app.get("/api/health")
async def health(): return {"ok": True, "service": "GoldDesk"}

@app.post("/api/login")
async def login(payload: LoginPayload, response: Response):
    try:
        account = Account(payload.golden_key.strip()).get()
        if not getattr(account, "username", None): raise ValueError("No profile")
    except Exception:
        raise HTTPException(401, "Не удалось войти. Проверь Golden Key.")
    sid = secrets.token_urlsafe(32)
    SESSIONS[sid] = account
    response.set_cookie(COOKIE_NAME, sid, httponly=True, secure=True, samesite="strict", max_age=43200, path="/")
    return {"ok": True, "username": account.username}

def get_account(request: Request) -> Account:
    account = SESSIONS.get(request.cookies.get(COOKIE_NAME, ""))
    if account is None: raise HTTPException(401, "Сессия истекла. Войди снова.")
    return account

def currency_name(v):
    return getattr(v, "value", None) or str(v or "")

def order_json(o):
    st = getattr(o.status, "name", None) or getattr(o.status, "value", str(o.status))
    dt = getattr(o, "date", None)
    return {"id":str(o.id),"description":o.description,"price":o.price,"currency":currency_name(o.currency),
            "buyer":o.buyer_username,"buyer_id":o.buyer_id,"chat_id":str(o.chat_id),
            "status":str(st),"date":dt.isoformat() if dt else "","category":o.subcategory_name,
            "amount":getattr(o,"amount",1)}

@app.get("/api/me")
async def me(request: Request):
    a=get_account(request)
    return {"username":getattr(a,"username","FunPay"),"balance":getattr(a,"total_balance",None),
            "currency":currency_name(getattr(a,"currency","")),"active_sales":getattr(a,"active_sales",0) or 0,
            "active_purchases":getattr(a,"active_purchases",0) or 0,"account_id":getattr(a,"id",None)}

@app.get("/api/orders")
async def orders(request: Request, status: str = "all"):
    a=get_account(request)
    try:
        _, rows, _, _ = a.get_sales(include_paid=True, include_closed=True, include_refunded=True)
        data=[order_json(x) for x in rows]
        if status != "all":
            aliases={"paid":["paid"],"closed":["closed"],"refunded":["refunded"]}
            data=[x for x in data if x["status"].lower().split(".")[-1] in aliases.get(status,[])]
        return {"items":data,"count":len(data)}
    except Exception as e: raise HTTPException(502, "FunPay не отдал заказы: "+str(e)[:180])

@app.get("/api/lots")
async def lots(request: Request):
    a=get_account(request); result=[]; errors=[]
    try:
        for category in a.categories:
            for sub in category.get_subcategories():
                if getattr(getattr(sub,"type",None),"name","") != "COMMON": continue
                try:
                    for lot in a.get_my_subcategory_lots(sub.id):
                        result.append({"id":str(lot.id),"title":lot.description or "Без названия","price":lot.price,
                            "currency":currency_name(lot.currency),"amount":lot.amount,"active":lot.active,
                            "auto":lot.auto,"category":getattr(sub,"name",""),"subcategory_id":sub.id,
                            "url":lot.public_link})
                except Exception as e: errors.append(str(e)[:100])
        return {"items":result,"count":len(result),"warnings":errors[:3]}
    except Exception as e: raise HTTPException(502,"Не удалось получить лоты: "+str(e)[:180])

@app.get("/api/lots/{lot_id}")
async def lot_detail(lot_id: int, request: Request):
    a=get_account(request)
    try:
        f=a.get_lot_fields(lot_id)
        raw=getattr(f,"_LotFields__fields",{})
        return {"id":lot_id,"title":f.title_ru,"description":f.description_ru,"price":f.price or 0,
                "amount":f.amount or 0,"active":f.active,"raw":raw}
    except Exception as e: raise HTTPException(502,"Не удалось открыть редактор лота: "+str(e)[:160])

@app.put("/api/lots/{lot_id}")
async def update_lot(lot_id:int, payload:LotUpdatePayload, request:Request):
    a=get_account(request)
    try:
        f=a.get_lot_fields(lot_id)
        raw=dict(getattr(f,"_LotFields__fields",{}))
        raw.update({"fields[summary][ru]":payload.title_ru,"fields[desc][ru]":payload.description_ru,
                    "price":str(payload.price),"amount":str(payload.amount)})
        if payload.active: raw["active"]="on"
        else: raw.pop("active",None)
        a.save_lot(types.LotFields(lot_id,raw,f.subcategory,f.currency,f.calc_result))
        return {"ok":True}
    except Exception as e: raise HTTPException(502,"FunPay не сохранил лот: "+str(e)[:180])

@app.post("/api/lots/{lot_id}/raise")
async def raise_lot(lot_id:int, request:Request):
    a=get_account(request)
    try:
        f=a.get_lot_fields(lot_id)
        sub=f.subcategory
        if not sub or not getattr(sub,"category",None): raise ValueError("Не удалось определить категорию лота")
        ok=a.raise_lots(sub.category.id,[sub])
        return {"ok":bool(ok)}
    except Exception as e: raise HTTPException(502,"Не удалось поднять лот: "+str(e)[:160])

@app.get("/api/chats")
async def chats(request:Request):
    a=get_account(request)
    try:
        rows=a.request_chats()
        return {"items":[{"id":str(c.id),"name":c.name or "Пользователь","last":c.last_message_text,
                          "unread":bool(c.unread)} for c in rows]}
    except Exception as e: raise HTTPException(502,"Не удалось загрузить чаты: "+str(e)[:160])

@app.get("/api/chats/{chat_id}")
async def chat_history(chat_id:str, request:Request):
    a=get_account(request)
    try:
        msgs=a.get_chat_history(chat_id)
        return {"items":[{"id":m.id,"author":m.author or ("Вы" if m.author_id==a.id else "FunPay"),
                          "mine":m.author_id==a.id,"text":m.text or ("Изображение" if m.image_link else ""),
                          "image":m.image_link,"date":""} for m in msgs]}
    except Exception as e: raise HTTPException(502,"Не удалось открыть переписку: "+str(e)[:160])

@app.post("/api/chats/{chat_id}")
async def send_chat_message(chat_id:str,payload:MessagePayload,request:Request):
    a=get_account(request)
    try:
        a.send_message(chat_id,payload.text)
        return {"ok":True}
    except Exception as e: raise HTTPException(502,"Сообщение не отправлено: "+str(e)[:160])

@app.get("/api/analytics")
async def analytics(request:Request):
    a=get_account(request)
    try:
        _, rows, _, _=a.get_sales(include_paid=True,include_closed=True,include_refunded=False)
        items=[order_json(x) for x in rows]
        days={}
        for x in items:
            key=x["date"][:10] or "Без даты"
            days[key]=days.get(key,0)+float(x["price"] or 0)
        return {"total":sum(float(x["price"] or 0) for x in items),"orders":len(items),
                "average":(sum(float(x["price"] or 0) for x in items)/len(items)) if items else 0,
                "days":[{"date":k,"sum":v} for k,v in sorted(days.items())[-14:]],
                "currencies":list({x["currency"] for x in items})}
    except Exception as e: raise HTTPException(502,"Аналитика временно недоступна: "+str(e)[:160])

@app.post("/api/logout")
async def logout(request:Request,response:Response):
    sid=request.cookies.get(COOKIE_NAME)
    if sid: SESSIONS.pop(sid,None)
    response.delete_cookie(COOKIE_NAME,path="/",secure=True,httponly=True,samesite="strict")
    return {"ok":True}
