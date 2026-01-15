import time
import json
import logging
import hmac
import hashlib
import uuid
from datetime import datetime, timezone
from fastapi import FastAPI, Request, Header, HTTPException, Depends, status, Response, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select, func, desc
from sqlalchemy.exc import IntegrityError
from app.config import settings
from app.storage import init_db, get_db, Message
from app.models import WebhookPayload
from sqlalchemy.ext.asyncio import AsyncSession

# --- LOGGING SETUP ---
logger = logging.getLogger("api")
logger.setLevel(settings.LOG_LEVEL)
handler = logging.StreamHandler()
handler.setFormatter(logging.Formatter('%(message)s'))
logger.addHandler(handler)

app = FastAPI()

# --- METRICS STORAGE ---
metrics_data = {
    "http_requests": {},
    "webhook_outcomes": {},
    "latency_buckets": {"100": 0, "500": 0, "Inf": 0}
}

# --- HELPER: UTC TIMESTAMP WITH 'Z' ---
def get_utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

# --- MIDDLEWARE ---
@app.middleware("http")
async def structured_logging_middleware(request: Request, call_next):
    start_time = time.time()
    request_id = str(uuid.uuid4())
    request.state.request_id = request_id
    
    response = await call_next(request)
    
    process_time = (time.time() - start_time) * 1000
    
    # Metrics Update
    path_key = f'{request.url.path}_{response.status_code}'
    metrics_data["http_requests"][path_key] = metrics_data["http_requests"].get(path_key, 0) + 1
    
    # Latency Buckets
    if process_time <= 100: metrics_data["latency_buckets"]["100"] += 1
    elif process_time <= 500: metrics_data["latency_buckets"]["500"] += 1
    else: metrics_data["latency_buckets"]["Inf"] += 1

    # Structured JSON Log (Avoid double logging for webhook)
    if not request.url.path.startswith("/webhook"):
        log_entry = {
            "ts": get_utc_now(),
            "level": "INFO",
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status": response.status_code,
            "latency_ms": round(process_time, 2)
        }
        print(json.dumps(log_entry))
        
    return response

# --- STARTUP ---
@app.on_event("startup")
async def on_startup():
    if not settings.WEBHOOK_SECRET:
        raise RuntimeError("WEBHOOK_SECRET env var is missing! App cannot start.")
    if not settings.DATABASE_URL:
        raise RuntimeError("DATABASE_URL env var is missing! App cannot start.")
    await init_db()

# --- HEALTH CHECKS ---
@app.get("/health/live")
async def health_live():
    return {"status": "alive"}

@app.get("/health/ready")
async def health_ready(db: AsyncSession = Depends(get_db)):
    if not settings.WEBHOOK_SECRET:
         return JSONResponse(status_code=503, content={"status": "secret_missing"})
    try:
        # Check DB connectivity
        await db.execute(select(1))
        return {"status": "ready"}
    except Exception:
        return JSONResponse(status_code=503, content={"status": "db_not_reachable"})

# --- METRICS ENDPOINT ---
@app.get("/metrics")
async def metrics():
    lines = []
    # 1. HTTP Requests
    for key, count in metrics_data["http_requests"].items():
        path, status_code = key.rsplit('_', 1)
        lines.append(f'http_requests_total{{path="{path}",status="{status_code}"}} {count}')
    
    # 2. Webhook Outcomes
    for result, count in metrics_data["webhook_outcomes"].items():
        lines.append(f'webhook_requests_total{{result="{result}"}} {count}')
    
    # 3. Latency Buckets (FIX: Adding proper Prometheus buckets)
    for le, count in metrics_data["latency_buckets"].items():
        label = "+Inf" if le == "Inf" else le
        lines.append(f'request_latency_ms_bucket{{le="{label}"}} {count}')
        
    # Add count and sum (Sum is approx here, usually requires tracking total time)
    lines.append(f'request_latency_ms_count {sum(metrics_data["latency_buckets"].values())}')
        
    return Response(content="\n".join(lines), media_type="text/plain")

# --- WEBHOOK HELPER ---
def verify_signature(body_bytes: bytes, signature: str):
    if not signature: return False
    expected = hmac.new(settings.WEBHOOK_SECRET.encode(), body_bytes, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)

def log_webhook_event(event_type):
    metrics_data["webhook_outcomes"][event_type] = metrics_data["webhook_outcomes"].get(event_type, 0) + 1

# --- 1. POST /webhook ---
@app.post("/webhook")
async def receive_webhook(
    request: Request, 
    x_signature: str = Header(None), 
    db: AsyncSession = Depends(get_db)
):
    start = time.time()
    body_bytes = await request.body()
    req_id = getattr(request.state, "request_id", str(uuid.uuid4()))

    def print_webhook_log(status_code, result, msg_id=None, dup=False):
        duration = round((time.time() - start) * 1000, 2)
        print(json.dumps({
            "ts": get_utc_now(), 
            "level": "INFO" if status_code < 500 else "ERROR",
            "request_id": req_id,
            "method": "POST",
            "path": "/webhook",
            "status": status_code,
            "latency_ms": duration,
            "message_id": msg_id,
            "dup": dup,
            "result": result
        }))

    if not verify_signature(body_bytes, x_signature):
        log_webhook_event("invalid_signature")
        print_webhook_log(401, "invalid_signature")
        return JSONResponse(status_code=401, content={"detail": "invalid signature"})

    try:
        payload = WebhookPayload.model_validate_json(body_bytes)
    except Exception as e:
        log_webhook_event("validation_error")
        print_webhook_log(422, "validation_error")
        return JSONResponse(status_code=422, content={"detail": str(e)})

    # Persistence
    new_msg = Message(
        message_id=payload.message_id,
        from_msisdn=payload.from_,
        to_msisdn=payload.to,
        ts=payload.ts,
        text=payload.text,
        created_at=get_utc_now()
    )

    try:
        db.add(new_msg)
        await db.commit()
        log_webhook_event("created")
        print_webhook_log(200, "created", payload.message_id, False)
        return {"status": "ok"}
        
    except IntegrityError:
        await db.rollback()
        log_webhook_event("duplicate")
        print_webhook_log(200, "duplicate", payload.message_id, True)
        return {"status": "ok"}

# --- 2. GET /messages ---
@app.get("/messages")
async def list_messages(
    limit: int = Query(50, ge=1, le=100), 
    offset: int = Query(0, ge=0), 
    from_: str | None = Query(None, alias="from"),
    since: str = None, 
    q: str = None,
    db: AsyncSession = Depends(get_db)
):
    query = select(Message)
    
    if from_:
        query = query.where(Message.from_msisdn == from_)
    if since:
        query = query.where(Message.ts >= since)
    if q:
        query = query.where(Message.text.ilike(f"%{q}%"))
        
    count_query = select(func.count()).select_from(query.subquery())
    total = await db.scalar(count_query)
    
    query = query.order_by(Message.ts.asc(), Message.message_id.asc()).limit(limit).offset(offset)
    
    result = await db.execute(query)
    messages = result.scalars().all()
    
    data = []
    for m in messages:
        data.append({
            "message_id": m.message_id,
            "from": m.from_msisdn,
            "to": m.to_msisdn,
            "ts": m.ts,
            "text": m.text
        })
        
    return {"data": data, "total": total or 0, "limit": limit, "offset": offset}

# --- 3. GET /stats ---
@app.get("/stats")
async def get_stats(db: AsyncSession = Depends(get_db)):
    total = await db.scalar(select(func.count(Message.message_id)))
    total_senders = await db.scalar(select(func.count(func.distinct(Message.from_msisdn))))

    senders_res = await db.execute(
        select(Message.from_msisdn, func.count(Message.message_id).label("count"))
        .group_by(Message.from_msisdn)
        .order_by(desc("count"))
        .limit(10)
    )
    senders = [{"from": row[0], "count": row[1]} for row in senders_res.all()]
    
    ts_res = await db.execute(select(func.min(Message.ts), func.max(Message.ts)))
    min_ts, max_ts = ts_res.one()
    
    return {
        "total_messages": total or 0,
        "senders_count": total_senders or 0,
        "messages_per_sender": senders,
        "first_message_ts": min_ts,
        "last_message_ts": max_ts
    }