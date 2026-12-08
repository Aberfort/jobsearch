from __future__ import annotations

from app.automator.adapters import (
    DJINNI_ADAPTER,
    DOU_ADAPTER,
    GENERIC_ADAPTER,
    WORK_UA_ADAPTER,
    SiteApplyAdapter,
    get_adapter_for_job,
)
from app.automator.worker import ApplyResult, PlaywrightApplyWorker

__all__ = [
    "ApplyResult",
    "DJINNI_ADAPTER",
    "DOU_ADAPTER",
    "GENERIC_ADAPTER",
    "PlaywrightApplyWorker",
    "SiteApplyAdapter",
    "WORK_UA_ADAPTER",
    "get_adapter_for_job",
]
