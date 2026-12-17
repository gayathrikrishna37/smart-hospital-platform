"""ServiceKit: the service template. Gives every microservice the same standards: database, outbox
relay, idempotent consumers, audit trail, failed-work table, health/ready, telemetry and errors."""
import datetime as dt
import json
import threading
import time
import uuid
from contextlib import asynccontextmanager, contextmanager

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy import DateTime, Integer, String, Text, create_engine, event, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

from . import config
from .auth import User, require_role, set_denied_hook
from .bus import get_transport
from .context import correlation_id_var
from .errors import AppError, InvalidEvent, install_error_handlers
from .logging import RECENT, log, patient_ref, setup_logging
from .middleware import RequestContextMiddleware
from .telemetry import current_traceparent, extract_context, metrics, setup_telemetry, span


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def iso(d: dt.datetime | None) -> str | None:
    return d.isoformat(timespec="seconds") + "Z" if d else None


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:6].upper()}"


def row(obj, *exclude) -> dict:
    out = {}
    for c in obj.__table__.columns:
        if c.name in exclude:
            continue
        v = getattr(obj, c.name)
        if isinstance(v, dt.datetime):
            v = iso(v)
        elif isinstance(v, str) and c.name.endswith("_json"):
            try:
                v = json.loads(v)
            except Exception:
                pass
            out[c.name[:-5]] = v
            continue
        out[c.name] = v
    return out


class ServiceKit:
    def __init__(self, name: str, short: str):
        self.name, self.short = name, short
        setup_logging(name)
        setup_telemetry(name)

        class Base(DeclarativeBase):
            pass

        self.Base = Base
        url = config.env("DATABASE_URL") or f"sqlite:///{(config.DATA_DIR / f'{short}.db').as_posix()}"
        if url.startswith("sqlite"):
            self.engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 30})

            @event.listens_for(self.engine, "connect")
            def _pragma(conn, _):
                cur = conn.cursor()
                cur.execute("PRAGMA journal_mode=WAL")
                cur.execute("PRAGMA busy_timeout=30000")
                cur.close()
        else:
            self.engine = create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5)
        self.SessionLocal = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.router = APIRouter(prefix="/v1")
        self.handlers: dict[str, list] = {}
        self.background: list = []
        self._define_models()
        set_denied_hook(self._on_denied)

    # ---------- models shared by every service ----------
    def _define_models(self):
        Base = self.Base

        class Outbox(Base):
            __tablename__ = "outbox"
            event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
            event_type: Mapped[str] = mapped_column(String(64))
            payload: Mapped[str] = mapped_column(Text)
            status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
            attempts: Mapped[int] = mapped_column(Integer, default=0)
            created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)
            sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime, nullable=True)

        class ProcessedEvent(Base):
            __tablename__ = "processed_events"
            event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
            event_type: Mapped[str] = mapped_column(String(64))
            processed_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)

        class AuditLog(Base):
            __tablename__ = "audit_log"
            id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
            ts: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow, index=True)
            actor: Mapped[str] = mapped_column(String(64))
            role: Mapped[str] = mapped_column(String(32))
            action: Mapped[str] = mapped_column(String(64))
            resource: Mapped[str] = mapped_column(String(128))
            patient_ref: Mapped[str | None] = mapped_column(String(16), nullable=True)
            purpose: Mapped[str | None] = mapped_column(String(64), nullable=True)
            outcome: Mapped[str] = mapped_column(String(16), default="allowed")
            correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

        class FailedWork(Base):
            __tablename__ = "failed_work"
            id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
            kind: Mapped[str] = mapped_column(String(32))
            ref: Mapped[str] = mapped_column(String(64))
            error_code: Mapped[str] = mapped_column(String(32))
            detail: Mapped[str] = mapped_column(Text, default="")
            status: Mapped[str] = mapped_column(String(16), default="open")
            created_at: Mapped[dt.datetime] = mapped_column(DateTime, default=utcnow)

        self.Outbox, self.ProcessedEvent, self.AuditLog, self.FailedWork = Outbox, ProcessedEvent, AuditLog, FailedWork

    # ---------- database ----------
    def db(self):
        s = self.SessionLocal()
        try:
            yield s
        finally:
            s.close()

    @contextmanager
    def session(self):
        s = self.SessionLocal()
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()

    # ---------- audit ----------
    def audit(self, s, user: User, action: str, resource: str, patient_id: str | None = None,
              purpose: str | None = None, outcome: str = "allowed"):
        s.add(self.AuditLog(actor=user.sub, role=user.role, action=action, resource=resource,
                            patient_ref=patient_ref(patient_id), purpose=purpose or user.role, outcome=outcome,
                            correlation_id=correlation_id_var.get()))
        metrics.inc("sh.audit.events", action=action.split(".")[0], role=user.role, outcome=outcome)
        log("audit." + action, audit=True, user_role=user.role, patient_ref=patient_ref(patient_id),
            resource=resource, outcome=outcome)

    def _on_denied(self, user, operation, reason, patient_id):
        with self.session() as s:
            s.add(self.AuditLog(actor=user.sub, role=user.role, action="access.denied", resource=operation[:128],
                                patient_ref=patient_ref(patient_id), purpose=reason[:64], outcome="denied",
                                correlation_id=correlation_id_var.get()))

    def failed_work(self, s, kind, ref, code, detail=""):
        s.add(self.FailedWork(kind=kind, ref=ref, error_code=code, detail=detail[:500]))

    # ---------- events: outbox ----------
    def publish(self, s, event_type: str, data: dict, patient_id: str | None = None) -> str:
        eid = uuid.uuid4().hex
        env = {"event_id": eid, "event_type": event_type, "event_version": 1,
               "occurred_at": iso(utcnow()), "producer": self.name,
               "correlation_id": correlation_id_var.get() or f"c-{uuid.uuid4().hex[:8]}",
               "traceparent": current_traceparent(), "patient_ref": patient_ref(patient_id),
               "data": {**data, **({"patient_id": patient_id} if patient_id else {})}}
        s.add(self.Outbox(event_id=eid, event_type=event_type, payload=json.dumps(env)))
        return eid

    def _relay_loop(self):
        transport = get_transport()
        while True:
            try:
                with self.session() as s:
                    rows = s.scalars(select(self.Outbox).where(self.Outbox.status == "pending")
                                     .order_by(self.Outbox.created_at).limit(50)).all()
                    for r in rows:
                        env = json.loads(r.payload)
                        try:
                            with span("event.publish", context=extract_context(env.get("traceparent")),
                                      event_type=r.event_type, event_id=r.event_id):
                                transport.send(env)
                            r.status, r.sent_at = "sent", utcnow()
                            metrics.inc("sh.events.published", event_type=r.event_type, service=self.short)
                        except Exception as e:
                            r.attempts += 1
                            metrics.inc("sh.events.publish_failed", event_type=r.event_type, service=self.short)
                            log("event.publish_failed", "WARNING", error_code="EVENT_PUBLISH_FAILED",
                                event_type=r.event_type, exception=type(e).__name__)
                            break
                    pending = s.scalar(text("SELECT COUNT(*) FROM outbox WHERE status='pending'"))
                    metrics.gauge("sh.outbox.backlog", pending or 0, service=self.short)
            except Exception as e:
                log("outbox.relay_error", "ERROR", exception=type(e).__name__)
            time.sleep(0.5)

    # ---------- events: idempotent consumer ----------
    def on(self, *event_types):
        def deco(fn):
            for et in event_types:
                self.handlers.setdefault(et, []).append(fn)
            return fn
        return deco

    def handle_event(self, env, delivery_count: int = 1) -> str:
        req = ("event_id", "event_type", "occurred_at", "producer", "data")
        if not isinstance(env, dict) or any(k not in env for k in req) or not isinstance(env.get("data"), dict):
            raise InvalidEvent("envelope missing required fields")
        et = env["event_type"]
        tok = correlation_id_var.set(env.get("correlation_id"))
        try:
            with span("event.consume", context=extract_context(env.get("traceparent")), event_type=et,
                      event_id=env["event_id"], delivery_count=delivery_count):
                with self.session() as s:
                    if s.get(self.ProcessedEvent, env["event_id"]):
                        metrics.inc("sh.events.duplicates", event_type=et, service=self.short)
                        return "duplicate"
                    try:
                        for h in self.handlers.get(et, []):
                            h(s, env)
                    except (KeyError, ValueError, TypeError) as e:
                        raise InvalidEvent(f"{type(e).__name__}: {e}")
                    s.add(self.ProcessedEvent(event_id=env["event_id"], event_type=et))
            metrics.inc("sh.events.consumed", event_type=et, service=self.short)
            try:
                occurred = dt.datetime.fromisoformat(env["occurred_at"].rstrip("Z"))
                metrics.observe("sh.events.latency_ms", (utcnow() - occurred).total_seconds() * 1000, event_type=et)
            except Exception:
                pass
            log("event.consumed", event_type=et, event_id=env["event_id"], patient_ref=env.get("patient_ref"))
            return "processed"
        finally:
            correlation_id_var.reset(tok)

    # ---------- app factory ----------
    def create_app(self, seed=None) -> FastAPI:
        kit = self

        @asynccontextmanager
        async def lifespan(app):
            kit.Base.metadata.create_all(kit.engine)
            if seed:
                with kit.session() as s:
                    seed(s)
            threading.Thread(target=kit._relay_loop, daemon=True, name="outbox-relay").start()
            if kit.handlers:
                get_transport().start_receiver(kit.short, kit.handle_event)
            for fn in kit.background:
                threading.Thread(target=fn, daemon=True, name=fn.__name__).start()
            log("service.started", transport=get_transport().name)
            yield

        app = FastAPI(title=self.name, version="1.0", lifespan=lifespan,
                      description=f"Smart Hospital Platform - {self.name} (v1)")
        app.add_middleware(RequestContextMiddleware, service=self.short)
        install_error_handlers(app)
        app.include_router(self.router)

        @app.get("/health", tags=["ops"])
        def health():
            return {"status": "ok", "service": kit.name}

        @app.get("/ready", tags=["ops"])
        def ready():
            try:
                with kit.engine.connect() as c:
                    c.execute(text("SELECT 1"))
            except Exception:
                return JSONResponse({"status": "not-ready", "dependency": "database"}, status_code=503)
            return {"status": "ready", "service": kit.name, "transport": get_transport().name}

        @app.get("/metrics-lite", tags=["ops"])
        def metrics_lite(user=Depends(require_role("admin", "sre"))):
            return metrics.snapshot()

        @app.get("/logs-lite", tags=["ops"])
        def logs_lite(user=Depends(require_role("admin", "sre"))):
            return list(RECENT)[-200:]

        @app.get("/v1/audit", tags=["ops"])
        def audit_list(limit: int = 200, user=Depends(require_role("admin"))):
            with kit.session() as s:
                rows = s.scalars(select(kit.AuditLog).order_by(kit.AuditLog.id.desc()).limit(min(limit, 500))).all()
                return [dict(row(r), service=kit.short) for r in rows]

        @app.get("/v1/failed-work", tags=["ops"])
        def failed_list(user=Depends(require_role("admin", "sre"))):
            with kit.session() as s:
                return [row(r) for r in s.scalars(select(kit.FailedWork).order_by(kit.FailedWork.id.desc()).limit(100))]

        @app.post("/v1/failed-work/{fid}/redrive", tags=["ops"])
        def failed_redrive(fid: int, user=Depends(require_role("admin", "sre"))):
            with kit.session() as s:
                fw = s.get(kit.FailedWork, fid)
                if not fw:
                    raise AppError("NOT_FOUND", "failed work not found", 404)
                fw.status = "redriven"
                if fw.kind == "outbox":
                    ob = s.get(kit.Outbox, fw.ref)
                    if ob:
                        ob.status = "pending"
                return row(fw)

        @app.post("/internal/events", tags=["ops"])
        async def internal_events(request: Request, user=Depends(require_role("service"))):
            try:
                env = await request.json()
            except Exception:
                return JSONResponse({"error": {"code": "EVENT_INVALID", "message": "not json"}}, status_code=422)
            dc = int(request.headers.get("x-delivery-count", "1"))
            try:
                result = await run_in_threadpool(kit.handle_event, env, dc)
            except InvalidEvent as e:
                log("event.invalid", "ERROR", error_code="EVENT_DEAD_LETTER", reason=str(e)[:120])
                return JSONResponse({"error": {"code": "EVENT_INVALID", "message": str(e)[:200]}}, status_code=422)
            return {"status": result}

        return app
