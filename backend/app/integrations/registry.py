from functools import lru_cache

from ..config import get_settings
from .base import ITSMConnector, ObservabilityConnector


@lru_cache
def get_itsm() -> ITSMConnector:
    if get_settings().servicenow_mode == "rest":
        from .servicenow_rest import RestServiceNow

        return RestServiceNow()
    from .servicenow_mock import MockServiceNow

    return MockServiceNow()


@lru_cache
def get_observability() -> ObservabilityConnector:
    if get_settings().dynatrace_mode == "rest":
        from .dynatrace_rest import RestDynatrace

        return RestDynatrace()
    from .dynatrace_mock import MockDynatrace

    return MockDynatrace()
