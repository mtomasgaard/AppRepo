"""The API: one function per method, registered with ``@endpoint`` in ``endpoints_*.py``."""

from .core import Api, ApiError, endpoint, is_mutating, list_endpoints, warm_up  # noqa: F401
