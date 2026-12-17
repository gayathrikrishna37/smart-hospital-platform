"""OpenTelemetry set-up (Azure Monitor when configured) plus an in-process metric registry that
feeds the built-in dashboards. Metric names follow section 7.3. Dimensions are low-cardinality only."""
import os
import threading
import time
from collections import defaultdict, deque
from contextlib import contextmanager

try:
    from opentelemetry import trace, metrics as otel_metrics
    from opentelemetry.propagate import inject, extract
    OTEL = True
except ImportError:  # pragma: no cover
    OTEL = False

AZURE_MONITOR_ON = False
tracer = trace.get_tracer("smarthospital") if OTEL else None
_meter = otel_metrics.get_meter("smarthospital") if OTEL else None


def setup_telemetry(service: str) -> None:
    global AZURE_MONITOR_ON, tracer, _meter
    os.environ.setdefault("OTEL_SERVICE_NAME", service)  # becomes cloud role name
    cs = os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING")
    if cs and OTEL and not AZURE_MONITOR_ON:
        try:
            from azure.monitor.opentelemetry import configure_azure_monitor
            configure_azure_monitor(connection_string=cs, logger_name="smarthospital",
                                    enable_live_metrics=True)
            AZURE_MONITOR_ON = True
        except Exception as e:  # never crash a service because telemetry failed
            print(f'{{"level":"WARNING","event":"telemetry.setup_failed","error":"{type(e).__name__}"}}')
    elif OTEL and os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT") and not AZURE_MONITOR_ON:
        # local/dev: send traces + metrics to an OpenTelemetry collector (docker-compose otel-collector)
        try:
            from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            from opentelemetry.sdk.metrics import MeterProvider
            from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
            from opentelemetry.sdk.resources import Resource
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor
            res = Resource.create({"service.name": os.environ["OTEL_SERVICE_NAME"]})
            tp = TracerProvider(resource=res)
            tp.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
            trace.set_tracer_provider(tp)
            otel_metrics.set_meter_provider(MeterProvider(resource=res, metric_readers=[
                PeriodicExportingMetricReader(OTLPMetricExporter(), export_interval_millis=15000)]))
            AZURE_MONITOR_ON = True  # an exporter is active (prevents double set-up)
        except Exception as e:
            print(f'{{"level":"WARNING","event":"telemetry.otlp_setup_failed","error":"{type(e).__name__}"}}')
    if OTEL:
        tracer = trace.get_tracer("smarthospital")
        _meter = otel_metrics.get_meter("smarthospital")


class Metrics:
    def __init__(self):
        self.lock = threading.Lock()
        self.counters: dict[tuple, float] = defaultdict(float)
        self.hists: dict[tuple, deque] = defaultdict(lambda: deque(maxlen=3000))
        self.gauges: dict[tuple, float] = {}
        self.series: dict[str, dict[int, float]] = defaultdict(dict)  # name -> minute -> value
        self._otel: dict[str, object] = {}

    @staticmethod
    def _key(name, dims):
        return (name, tuple(sorted((k, str(v)) for k, v in dims.items())))

    def _instrument(self, kind, name):
        if not _meter:
            return None
        k = kind + name
        if k not in self._otel:
            try:
                if kind == "c":
                    self._otel[k] = _meter.create_counter(name)
                elif kind == "h":
                    self._otel[k] = _meter.create_histogram(name)
                else:
                    self._otel[k] = _meter.create_gauge(name)
            except Exception:
                self._otel[k] = None
        return self._otel[k]

    def inc(self, name: str, value: float = 1, **dims):
        minute = int(time.time() // 60)
        with self.lock:
            self.counters[self._key(name, dims)] += value
            s = self.series[name]
            s[minute] = s.get(minute, 0) + value
            if len(s) > 180:
                for m in sorted(s)[:-180]:
                    s.pop(m, None)
        inst = self._instrument("c", name)
        if inst:
            inst.add(value, {k: str(v) for k, v in dims.items()})

    def observe(self, name: str, value: float, **dims):
        with self.lock:
            self.hists[self._key(name, dims)].append((time.time(), float(value)))
        inst = self._instrument("h", name)
        if inst:
            inst.record(value, {k: str(v) for k, v in dims.items()})

    def gauge(self, name: str, value: float, **dims):
        with self.lock:
            self.gauges[self._key(name, dims)] = float(value)
        inst = self._instrument("g", name)
        if inst:
            try:
                inst.set(value, {k: str(v) for k, v in dims.items()})
            except Exception:
                pass

    @staticmethod
    def _pct(vals, p):
        if not vals:
            return 0
        s = sorted(vals)
        return s[min(len(s) - 1, int(round(p / 100 * (len(s) - 1))))]

    def snapshot(self) -> dict:
        with self.lock:
            counters = [{"name": k[0], "dims": dict(k[1]), "value": v} for k, v in self.counters.items()]
            hists = []
            for k, dq in self.hists.items():
                vals = [v for _, v in dq]
                hists.append({"name": k[0], "dims": dict(k[1]), "count": len(vals),
                              "avg": round(sum(vals) / len(vals), 1) if vals else 0,
                              "p50": round(self._pct(vals, 50), 1), "p95": round(self._pct(vals, 95), 1)})
            gauges = [{"name": k[0], "dims": dict(k[1]), "value": v} for k, v in self.gauges.items()]
            series = {n: sorted(s.items()) for n, s in self.series.items()}
        return {"counters": counters, "histograms": hists, "gauges": gauges, "series": series}


metrics = Metrics()


@contextmanager
def span(name: str, context=None, **attrs):
    if not OTEL or tracer is None:
        yield None
        return
    clean = {k: (v if isinstance(v, (str, int, float, bool)) else str(v)) for k, v in attrs.items() if v is not None}
    with tracer.start_as_current_span(name, context=context, attributes=clean) as sp:
        yield sp


def inject_headers(headers: dict) -> dict:
    if OTEL:
        inject(headers)
    return headers


def current_traceparent() -> str | None:
    carrier: dict = {}
    inject_headers(carrier)
    return carrier.get("traceparent")


def extract_context(traceparent: str | None):
    if not OTEL or not traceparent:
        return None
    return extract({"traceparent": traceparent})


def record_error(code: str):
    if OTEL:
        try:
            sp = trace.get_current_span()
            sp.set_attribute("error.code", code)
        except Exception:
            pass
