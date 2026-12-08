"""FastAPI application: a thin HTTP layer over ddsnaps.service.Service.

Run (from the repository root):

    uvicorn backend.main:create_app --factory --reload --port 8000

Interactive API docs: http://localhost:8000/api/docs
"""

import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Optional

from fastapi import (Depends, FastAPI, File, Form, Header, HTTPException, Request,
                     Response, UploadFile)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ddsnaps import __version__
from ddsnaps.config import Settings, load_settings
from ddsnaps.service import Service, ServiceError

# Content-Security-Policy for the web pages (not applied to /api, so /api/docs keeps working).
_CSP = ("default-src 'self'; img-src 'self' blob: data:; media-src 'self' blob:; "
        "style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


class RegisterIn(BaseModel):
    email: str = Field(max_length=254)
    name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=8, max_length=200)


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class EventIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    expires_in_days: Optional[int] = Field(default=None, ge=1, le=365)


class EventPatch(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    description: Optional[str] = Field(default=None, max_length=1000)
    default_threshold: Optional[float] = Field(default=None, ge=0, le=1)


class DownloadIn(BaseModel):
    image_ids: List[str] = Field(min_length=1, max_length=2000)


def create_app(settings: Optional[Settings] = None, service: Optional[Service] = None) -> FastAPI:
    settings = settings or load_settings()
    svc = service or Service(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        svc.start_worker()  # background indexing of uploaded photos
        try:
            yield
        finally:
            svc.stop_worker()

    app = FastAPI(title="Data Dive Snaps", version=__version__, lifespan=lifespan,
                  docs_url="/api/docs", redoc_url=None, openapi_url="/api/openapi.json")
    app.state.service = svc

    if settings.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins),
                           allow_methods=["*"], allow_headers=["Authorization", "Content-Type"],
                           expose_headers=["Content-Disposition"])

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        # Keeps the secret link out of the Referer header if a page ever links elsewhere.
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        else:
            response.headers.setdefault("Content-Security-Policy", _CSP)
            response.headers.setdefault("Permissions-Policy", "camera=(self), microphone=(), geolocation=()")
        return response

    @app.exception_handler(ServiceError)
    async def service_error_handler(request: Request, exc: ServiceError):
        return JSONResponse(status_code=exc.status, content={"detail": exc.message})

    def client_key(request: Request) -> str:
        if settings.trust_proxy:  # only when running behind your own reverse proxy
            forwarded = request.headers.get("x-forwarded-for", "")
            if forwarded:
                return forwarded.split(",")[0].strip()
        return request.client.host if request.client else "unknown"

    def current_user(authorization: Optional[str] = Header(default=None)) -> dict:
        scheme, _, token = (authorization or "").partition(" ")
        user = svc.user_from_token(token.strip()) if scheme.lower() == "bearer" else None
        if not user:
            raise HTTPException(status_code=401, detail="Please sign in.",
                                headers={"WWW-Authenticate": "Bearer"})
        return user

    # ------------------------------------------------------------------ health
    @app.get("/api/health")
    def health():
        return {"status": "ok", "version": __version__, "backend": settings.backend}

    # ------------------------------------------------------------------ accounts
    @app.post("/api/auth/register", status_code=201)
    def register(body: RegisterIn, request: Request):
        return svc.register(body.email, body.name, body.password, client_key(request))

    @app.post("/api/auth/login")
    def login(body: LoginIn, request: Request):
        return svc.login(body.email, body.password, client_key(request))

    @app.get("/api/auth/me")
    def me(user: dict = Depends(current_user)):
        return user

    # ------------------------------------------------------------------ organizer: events
    @app.get("/api/events")
    def list_events(user: dict = Depends(current_user)):
        return svc.list_events(user["id"])

    @app.post("/api/events", status_code=201)
    def create_event(body: EventIn, user: dict = Depends(current_user)):
        return svc.create_event(user["id"], body.name, body.description, body.expires_in_days)

    @app.get("/api/events/{event_id}")
    def get_event(event_id: str, user: dict = Depends(current_user)):
        return svc.get_event(user["id"], event_id)

    @app.patch("/api/events/{event_id}")
    def patch_event(event_id: str, body: EventPatch, user: dict = Depends(current_user)):
        return svc.update_event(user["id"], event_id, body.name, body.description, body.default_threshold)

    @app.post("/api/events/{event_id}/rotate-link")
    def rotate_link(event_id: str, user: dict = Depends(current_user)):
        return svc.rotate_link(user["id"], event_id)

    @app.delete("/api/events/{event_id}", status_code=204, response_class=Response)
    def delete_event(event_id: str, user: dict = Depends(current_user)):
        svc.delete_event(user["id"], event_id)
        return Response(status_code=204)

    # ------------------------------------------------------------------ organizer: photos
    @app.post("/api/events/{event_id}/images", status_code=202)
    def upload_images(event_id: str, files: List[UploadFile] = File(...),
                      user: dict = Depends(current_user)):
        if len(files) > settings.max_files_per_request:
            raise HTTPException(status_code=413,
                                detail=f"Send at most {settings.max_files_per_request} photos per request.")
        payload = [(f.filename or "photo", f.file.read(settings.max_upload_bytes + 1)) for f in files]
        return svc.add_images(user["id"], event_id, payload)

    @app.get("/api/events/{event_id}/images")
    def list_images(event_id: str, offset: int = 0, limit: int = 60, user: dict = Depends(current_user)):
        return svc.list_images(user["id"], event_id, offset, limit)

    @app.delete("/api/events/{event_id}/images/{image_id}", status_code=204, response_class=Response)
    def delete_image(event_id: str, image_id: str, user: dict = Depends(current_user)):
        svc.delete_image(user["id"], event_id, image_id)
        return Response(status_code=204)

    # ------------------------------------------------------------------ guests (secret link)
    @app.get("/api/public/{token}")
    def public_event(token: str, request: Request):
        return svc.public_view(svc.resolve_link(token, client_key(request)))

    @app.post("/api/public/{token}/search")
    def public_search(token: str, request: Request, file: UploadFile = File(...),
                      threshold: Optional[float] = Form(default=None)):
        row = svc.resolve_link(token, client_key(request))
        data = file.file.read(settings.max_query_bytes + 1)
        return svc.search(row, data, threshold)

    @app.get("/api/public/{token}/images/{image_id}/{kind}")
    def public_image(token: str, image_id: str, kind: str, request: Request):
        row = svc.resolve_link(token, client_key(request))
        path, media_type = svc.image_path(row["id"], image_id, kind)
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Photo not found.")
        return FileResponse(path, media_type=media_type,
                            headers={"Cache-Control": "private, max-age=3600"})

    @app.post("/api/public/{token}/download")
    def public_download(token: str, body: DownloadIn, request: Request):
        row = svc.resolve_link(token, client_key(request))
        spool, size = svc.build_zip(row["id"], body.image_ids)

        def stream():
            try:
                while True:
                    chunk = spool.read(1024 * 1024)
                    if not chunk:
                        break
                    yield chunk
            finally:
                spool.close()

        safe = re.sub(r"[^A-Za-z0-9._-]+", "_", row["name"]).strip("_")[:60] or "photos"
        return StreamingResponse(
            stream(), media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{safe}_photos.zip"',
                     "Content-Length": str(size)})

    # ------------------------------------------------------------------ built website (production)
    dist = Path(settings.frontend_dist).resolve() if settings.frontend_dist else None
    if dist and (dist / "index.html").is_file():
        if (dist / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{full_path:path}", include_in_schema=False)
        def website(full_path: str):
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404)
            candidate = (dist / full_path).resolve()
            if full_path and candidate.is_file() and dist in candidate.parents:
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")  # React Router handles the path

    return app
