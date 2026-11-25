"""Transport-agnostic application API.

Endpoints live in ``logatlas/api/endpoints_*.py`` modules and register
themselves with :func:`logatlas.api.core.endpoint`. Every transport (the
pywebview JS bridge, the stdio bridge used by tests) funnels through
``Api.call(method, params_json) -> json string``.
"""

from .core import Api, ApiError, endpoint, is_mutating, list_endpoints, warm_up

__all__ = ["Api", "ApiError", "endpoint", "is_mutating", "list_endpoints", "warm_up"]
