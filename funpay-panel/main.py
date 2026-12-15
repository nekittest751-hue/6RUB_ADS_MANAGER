import os, secrets, logging, threading, json, importlib.util, time
from pathlib import Path
from datetime import datetime
from typing import Any
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from FunPayAPI import Account, types, Runner, enums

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


BOT_CONFIG = {}
BOT_THREADS = {}
BOT_STATS = {}
BOT_LOCK = threading.RLock()
PLUGINS_DIR = Path("plugins")
PLUGINS_DIR.mkdir(exist_ok=True)
DEFAULT_BOT_CONFIG = {
    "welcome_enabled": False, "welcome_text": "Привет! Спасибо за сообщение. Скоро отвечу 🙂",
    "commands_enabled": True, "commands": [{"trigger": "!help", "response": "Доступные команды: !help — помощь."}],
    "delivery_enabled": False, "delivery_rules": [], "raise_enabled": False,
    "raise_interval_hours": 24, "plugins_enabled": []
}

class BotConfigPayload(BaseModel):
    welcome_enabled: bool = False
    welcome_text: str = Field(default="Привет! Спасибо за сообщение. Скоро отвечу 🙂", max_length=2000)
    commands_enabled: bool = True
    commands: list[dict] = Field(default_factory=list, max_length=30)
    delivery_enabled: bool = False
    delivery_rules: list[dict] = Field(default_factory=list, max_length=50)
    raise_enabled: bool = False
    raise_interval_hours: int = Field(default=24, ge=24, le=168)
    plugins_enabled: list[str] = Field(default_factory=list, max_length=30)

def _sid(request):
    sid=request.cookies.get(COOKIE_NAME, "")
    if sid not in SESSIONS: raise HTTPException(401, "Сессия истекла. Войди снова.")
    return sid

def _cfg(sid):
    with BOT_LOCK:
        if sid not in BOT_CONFIG: BOT_CONFIG[sid]=json.loads(json.dumps(DEFAULT_BOT_CONFIG))
        return BOT_CONFIG[sid]

def _plugins():
    return [{"id":p.stem,"name":p.stem.replace("_"," ").title(),"file":p.name}
            for p in sorted(PLUGINS_DIR.glob("*.py")) if not p.name.startswith("_")]

def _run_plugins(cfg,event,account):
    # Only trusted server-side Python files are loaded. Public .py uploads are intentionally unsupported.
    for plugin_id in cfg.get("plugins_enabled",[]):
        path=PLUGINS_DIR/(str(plugin_id)+".py")
        if not path.is_file() or path.name.startswith("_"): continue
        try:
            spec=importlib.util.spec_from_file_location("golddesk_plugin_"+path.stem,path)
            if not spec or not spec.loader: continue
            module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
            hook=getattr(module,"on_event",None)
            if callable(hook): hook(event,{"account":account,"send_message":account.send_message})
        except Exception: logging.exception("GoldDesk plugin failed: %s",path.name)

def _auto_raise_worker(sid,account,stop_event):
    next_raise=time.time()+int(_cfg(sid).get("raise_interval_hours",24))*3600
    while not stop_event.wait(30):
        cfg=_cfg(sid)
        if not cfg.get("raise_enabled"):
            next_raise=time.time()+int(cfg.get("raise_interval_hours",24))*3600
            continue
        if time.time()<next_raise: continue
        try:
            raised=0
            for category in account.categories:
                for sub in category.get_subcategories():
                    if getattr(getattr(sub,"type",None),"name","")!="COMMON": continue
                    own_lots=account.get_my_subcategory_lots(sub.id)
                    if own_lots:
                        account.raise_lots(category.id,[sub])
                        raised+=len(own_lots)
            BOT_STATS.setdefault(sid,{})["raised_lots"]=raised
            BOT_STATS.setdefault(sid,{})["last_raise"]=int(time.time())
            next_raise=time.time()+int(cfg.get("raise_interval_hours",24))*3600
        except Exception as exc:
            BOT_STATS.setdefault(sid,{})["last_error"]="Автоподнятие: "+str(exc)[:200]
            logging.exception("GoldDesk auto raise failed")
            next_raise=time.time()+3600

def _bot_worker(sid,account,stop_event):
    try:
        runner=Runner(account)
        for event in runner.listen(requests_delay=5):
            if stop_event.is_set(): break
            cfg=_cfg(sid)
            stats=BOT_STATS.setdefault(sid,{"events":0,"sent":0,"delivered":0,"last_error":""})
            try:
                stats["events"]+=1
                if event.type is enums.EventTypes.NEW_MESSAGE:
                    msg=event.message
                    if getattr(msg,"author_id",None)==getattr(account,"id",None): continue
                    text=(getattr(msg,"text","") or "").strip()
                    chat_id=getattr(msg,"chat_id",None)
                    if chat_id is None: continue
                    if cfg.get("commands_enabled"):
                        for command in cfg.get("commands",[]):
                            trigger=str(command.get("trigger","")).strip()
                            answer=str(command.get("response","")).strip()
                            if trigger and answer and text.lower()==trigger.lower():
                                account.send_message(chat_id,answer[:4000]); stats["sent"]+=1
                                break
                    if cfg.get("welcome_enabled"):
                        welcomed=BOT_STATS.setdefault(sid,{}).setdefault("welcomed_chats",[])
                        if str(chat_id) not in welcomed and cfg.get("welcome_text"):
                            account.send_message(chat_id,str(cfg["welcome_text"])[:4000])
                            welcomed.append(str(chat_id)); stats["sent"]+=1
                elif event.type is enums.EventTypes.NEW_ORDER and cfg.get("delivery_enabled"):
                    order=event.order; order_id=str(getattr(order,"id",""))
                    delivered=BOT_STATS.setdefault(sid,{}).setdefault("delivered_orders",[])
                    if order_id and order_id not in delivered:
                        title=str(getattr(order,"description","") or "").lower()
                        for rule in cfg.get("delivery_rules",[]):
                            keyword=str(rule.get("keyword","")).strip().lower()
                            product=str(rule.get("text","")).strip()
                            if keyword and product and keyword in title:
                                account.send_message(order.chat_id,product[:4000])
                                delivered.append(order_id); stats["delivered"]+=1; stats["sent"]+=1
                                break
                _run_plugins(cfg,event,account)
            except Exception as exc:
                stats["last_error"]=str(exc)[:240]; logging.exception("GoldDesk bot event failed")
    except Exception as exc:
        BOT_STATS.setdefault(sid,{})["last_error"]=str(exc)[:240]
        logging.exception("GoldDesk bot worker stopped")
    finally:
        with BOT_LOCK:
            worker=BOT_THREADS.get(sid)
            if worker: worker["stop"].set()
            BOT_THREADS.pop(sid,None)

@app.get("/api/bot/config")
async def get_bot_config(request: Request):
    sid=_sid(request); cfg=_cfg(sid)
    with BOT_LOCK: running=sid in BOT_THREADS and BOT_THREADS[sid]["thread"].is_alive()
    stats=BOT_STATS.get(sid,{})
    return {"config":cfg,"running":running,
            "stats":{k:v for k,v in stats.items() if k not in ("welcomed_chats","delivered_orders")},
            "plugins":_plugins()}

@app.put("/api/bot/config")
async def save_bot_config(payload: BotConfigPayload,request:Request):
    sid=_sid(request); cfg=payload.model_dump()
    known={p["id"] for p in _plugins()}
    cfg["plugins_enabled"]=[x for x in cfg["plugins_enabled"] if x in known]
    cfg["commands"]=[{"trigger":str(x.get("trigger",""))[:80],"response":str(x.get("response",""))[:2000]}
                     for x in cfg["commands"] if isinstance(x,dict)]
    cfg["delivery_rules"]=[{"keyword":str(x.get("keyword",""))[:120],"text":str(x.get("text",""))[:2000]}
                           for x in cfg["delivery_rules"] if isinstance(x,dict)]
    with BOT_LOCK: BOT_CONFIG[sid]=cfg
    return {"ok":True}

@app.post("/api/bot/start")
async def bot_start(request:Request):
    sid=_sid(request)
    with BOT_LOCK:
        current=BOT_THREADS.get(sid)
        if current and current["thread"].is_alive(): return {"ok":True,"running":True}
        stop=threading.Event()
        thread=threading.Thread(target=_bot_worker,args=(sid,SESSIONS[sid],stop),daemon=True)
        raise_thread=threading.Thread(target=_auto_raise_worker,args=(sid,SESSIONS[sid],stop),daemon=True)
        BOT_THREADS[sid]={"thread":thread,"raise_thread":raise_thread,"stop":stop}
        thread.start(); raise_thread.start()
    return {"ok":True,"running":True}

@app.post("/api/bot/stop")
async def bot_stop(request:Request):
    sid=_sid(request)
    with BOT_LOCK:
        worker=BOT_THREADS.get(sid)
        if worker: worker["stop"].set()
    return {"ok":True,"stopping":bool(worker)}


@app.post("/api/logout")
async def logout(request:Request,response:Response):
    sid=request.cookies.get(COOKIE_NAME)
    if sid:
        worker=BOT_THREADS.get(sid)
        if worker: worker["stop"].set()
        SESSIONS.pop(sid,None)
        BOT_CONFIG.pop(sid,None)
        BOT_STATS.pop(sid,None)
    response.delete_cookie(COOKIE_NAME,path="/",secure=True,httponly=True,samesite="strict")
    return {"ok":True}
