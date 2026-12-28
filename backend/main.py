from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import ALLOWED_ORIGINS, EXTENSION_ORIGIN_REGEX
from app.routers import (
    accounts,
    analytics,
    attachments,
    auth,
    competitions,
    copy_streams,
    journal,
    pairs,
)

app = FastAPI(title="TradeLab API", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_origin_regex=EXTENSION_ORIGIN_REGEX,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def handle_options_preflight(request: Request, call_next):
    if request.method == "OPTIONS":
        origin = request.headers.get("origin", "")
        headers = {
            "Access-Control-Allow-Methods": "GET, POST, PUT, PATCH, DELETE, OPTIONS",
            "Access-Control-Allow-Headers": request.headers.get(
                "access-control-request-headers",
                "Authorization, Content-Type, X-Client-Source",
            ),
            "Access-Control-Max-Age": "86400",
        }
        if origin in ALLOWED_ORIGINS or origin.startswith("chrome-extension://"):
            headers["Access-Control-Allow-Origin"] = origin
            headers["Access-Control-Allow-Credentials"] = "true"
            headers["Vary"] = "Origin"
        return Response(status_code=204, headers=headers)
    return await call_next(request)


@app.get("/health")
def health_check():
    return {"ok": True, "service": "tradelab-api"}


app.include_router(auth.router)
app.include_router(pairs.router)
app.include_router(accounts.router)
app.include_router(competitions.router)
app.include_router(copy_streams.router)
app.include_router(journal.router)
app.include_router(attachments.router)
app.include_router(analytics.router)