"""Event transport. Azure Service Bus (topic + per-service subscription) when configured,
otherwise the local dev broker (services/broker) which mimics retries and dead-lettering."""
import json
import threading
import time

import httpx

from . import config
from .auth import service_token
from .errors import InvalidEvent
from .logging import log
from .telemetry import metrics


class HttpBrokerTransport:
    name = "local-broker"

    def __init__(self):
        self.client = httpx.Client(timeout=5.0)

    def send(self, envelope: dict) -> None:
        r = self.client.post(config.BROKER_URL + "/v1/publish", json=envelope,
                             headers={"authorization": f"Bearer {service_token()}"})
        r.raise_for_status()

    def start_receiver(self, subscription: str, handler) -> None:
        pass  # the local broker pushes to /internal/events


class ServiceBusTransport:
    name = "azure-service-bus"

    def __init__(self, conn: str, topic: str):
        from azure.servicebus import ServiceBusClient
        self.client = ServiceBusClient.from_connection_string(conn)
        self.topic = topic
        self._sender = None
        self._lock = threading.Lock()

    def send(self, envelope: dict) -> None:
        from azure.servicebus import ServiceBusMessage
        with self._lock:
            if self._sender is None:
                self._sender = self.client.get_topic_sender(self.topic)
            msg = ServiceBusMessage(json.dumps(envelope), message_id=envelope["event_id"],
                                    correlation_id=envelope.get("correlation_id"),
                                    application_properties={"event_type": envelope["event_type"]})
            self._sender.send_messages(msg)

    def start_receiver(self, subscription: str, handler) -> None:
        def loop():
            while True:
                try:
                    with self.client.get_subscription_receiver(self.topic, subscription, max_wait_time=5) as rx:
                        for msg in rx:
                            try:
                                body = b"".join(msg.body) if not isinstance(msg.body, (bytes, str)) else msg.body
                                env = json.loads(body)
                                handler(env, msg.delivery_count or 1)
                                rx.complete_message(msg)
                            except (InvalidEvent, json.JSONDecodeError) as e:
                                metrics.inc("sh.events.dead_lettered", event_type="unknown", service=subscription)
                                log("event.dead_lettered", "ERROR", error_code="EVENT_DEAD_LETTER", reason=str(e)[:120])
                                rx.dead_letter_message(msg, reason="EVENT_INVALID", error_description=str(e)[:200])
                            except Exception as e:
                                log("event.consume_failed", "WARNING", error_code="EVENT_CONSUME_FAILED",
                                    exception=type(e).__name__)
                                rx.abandon_message(msg)
                except Exception as e:
                    log("servicebus.receiver_error", "ERROR", error_code="DEP_UNAVAILABLE", exception=type(e).__name__)
                    time.sleep(5)
        threading.Thread(target=loop, daemon=True, name=f"sb-{subscription}").start()


_transport = None


def get_transport():
    global _transport
    if _transport is None:
        if config.SERVICEBUS_CONNECTION_STRING:
            _transport = ServiceBusTransport(config.SERVICEBUS_CONNECTION_STRING, config.SERVICEBUS_TOPIC)
        else:
            _transport = HttpBrokerTransport()
    return _transport
