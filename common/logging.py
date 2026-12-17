"""Structured JSON logging (section 7.4). Never log names, contacts, notes or lab values."""
import datetime as dt
import hashlib
import hmac
import json
import logging
import sys
from collections import deque

from . import config
from .context import correlation_id_var, user_role_var

SERVICE = "unknown"
_logger = logging.getLogger("smarthospital")
RECENT: deque = deque(maxlen=400)
_RESERVED = set(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {"message", "asctime"}


def _trace_id() -> str | None:
    try:
        from opentelemetry import trace
        ctx = trace.get_current_span().get_span_context()
        return format(ctx.trace_id, "032x") if ctx and ctx.trace_id else None
    except Exception:
        return None


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        d = {
            "ts": dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "level": record.levelname,
            "service": SERVICE,
            "event": getattr(record, "event", record.getMessage()),
        }
        for k, v in record.__dict__.items():
            if k not in _RESERVED and k not in d and not k.startswith("_"):
                d[k] = v
        if record.exc_info:
            d["exception"] = self.formatException(record.exc_info)
        return json.dumps(d, default=str)


def setup_logging(service: str, level: str | None = None) -> None:
    global SERVICE
    SERVICE = service
    _logger.setLevel(level or config.env("LOG_LEVEL", "INFO"))
    _logger.propagate = False
    if not any(isinstance(h.formatter, JsonFormatter) for h in _logger.handlers):
        h = logging.StreamHandler(sys.stdout)
        h.setFormatter(JsonFormatter())
        _logger.addHandler(h)


def log(event: str, level: str = "INFO", exc_info=None, **fields) -> None:
    fields = {k: v for k, v in fields.items() if v is not None}
    fields.setdefault("correlation_id", correlation_id_var.get())
    fields.setdefault("trace_id", _trace_id())
    if user_role_var.get() and "user_role" not in fields:
        fields["user_role"] = user_role_var.get()
    fields["event"] = event
    lvl = getattr(logging, level.upper(), logging.INFO)
    _logger.log(lvl, event, extra=fields, exc_info=exc_info)
    RECENT.append({"ts": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                   "level": level.upper(), "service": SERVICE, **{k: v for k, v in fields.items()}})


def patient_ref(patient_id: str | None) -> str | None:
    """Keyed hash so support staff can follow a case without seeing identity."""
    if not patient_id:
        return None
    mac = hmac.new(config.PATIENT_REF_HMAC_KEY.encode(), patient_id.encode(), hashlib.sha256)
    return "p_" + mac.hexdigest()[:8]
