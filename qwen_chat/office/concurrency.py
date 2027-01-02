"""Shared concurrency limits for background Office vLLM calls and LibreOffice subprocesses."""

from __future__ import annotations

import asyncio
import os
import threading
from weakref import WeakKeyDictionary

_SEMAPHORES: WeakKeyDictionary[asyncio.AbstractEventLoop, tuple[int, asyncio.Semaphore]] = WeakKeyDictionary()
_LO_LOCK = threading.Lock()
_LO_SEM: tuple[int, threading.BoundedSemaphore] | None = None


def office_bg_concurrency() -> int:
    raw = os.getenv("QWEN_OFFICE_BG_CONCURRENCY", "4").strip()
    if raw.isdecimal() and len(raw) <= 2:
        return max(1, min(8, int(raw)))
    return 4


def libreoffice_concurrency() -> int:
    raw = os.getenv("QWEN_LO_CONCURRENCY", "2").strip()
    if raw.isdecimal() and len(raw) <= 2:
        return max(1, min(4, int(raw)))
    return 2


def get_office_vllm_semaphore() -> asyncio.Semaphore:
    """Return a shared per-event-loop semaphore capping total background Office vLLM calls."""
    loop = asyncio.get_running_loop()
    limit = office_bg_concurrency()
    cached = _SEMAPHORES.get(loop)
    if cached is not None and cached[0] == limit:
        return cached[1]
    sem = asyncio.Semaphore(limit)
    _SEMAPHORES[loop] = (limit, sem)
    return sem


def get_libreoffice_thread_semaphore() -> threading.BoundedSemaphore:
    """Return a shared process-wide semaphore capping concurrent LibreOffice (soffice) subprocesses."""
    global _LO_SEM
    limit = libreoffice_concurrency()
    with _LO_LOCK:
        if _LO_SEM is not None and _LO_SEM[0] == limit:
            return _LO_SEM[1]
        sem = threading.BoundedSemaphore(limit)
        _LO_SEM = (limit, sem)
        return sem
