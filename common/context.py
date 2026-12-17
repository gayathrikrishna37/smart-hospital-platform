from contextvars import ContextVar

correlation_id_var: ContextVar[str | None] = ContextVar("correlation_id", default=None)
user_role_var: ContextVar[str | None] = ContextVar("user_role", default=None)
