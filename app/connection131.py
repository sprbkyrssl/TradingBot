"""Read-only Demo connectivity state. Never sends an order or enables trading."""
from threading import Lock
import time
from fastapi import HTTPException
from . import testnet as demo

FRESH_MS=90000
INTERVAL_MS=30000

def now():
    return time.time_ns()//1_000_000

class Connection:
    def __init__(self):
        self.lock=Lock()
        self.data_lock=Lock()
        self.last_ok=0
        self.last_attempt=0
        self.retry_at=0
        self.error=None

    def success(self, stamp=None):
        stamp=now() if stamp is None else stamp
        with self.data_lock:
            self.last_ok=self.last_attempt=stamp
            self.retry_at=stamp+INTERVAL_MS
            self.error=None

    def failure(self, exc):
        stamp=now()
        code=exc.status_code if isinstance(exc,HTTPException) else 502
        # Only trusted internal HTTP error details, never raw exception or credentials.
        detail=exc.detail if isinstance(exc,HTTPException) and isinstance(exc.detail,str) else "Не удалось проверить демосчёт"
        with self.data_lock:
            self.last_attempt=stamp
            self.retry_at=stamp+(300000 if code==429 else INTERVAL_MS)
            self.error=dict(http_status=code,message=detail)

    def view(self, enabled=None):
        enabled=demo.enabled() if enabled is None else enabled
        with self.data_lock:
            state=("disabled" if not enabled else "checking" if self.lock.locked() else
                   "error" if self.error else "verified" if self.last_ok and 0<=now()-self.last_ok<=FRESH_MS else
                   "stale" if self.last_ok else "unchecked")
            return dict(state=state,enabled=enabled,verified_ms=self.last_ok,
                        attempt_ms=self.last_attempt,retry_ms=self.retry_at,error=self.error if enabled else None,
                        host=demo.HOST,read_only=True)

    def probe(self, identity_check, force=False):
        if not demo.enabled():return self.view(False)
        if not self.lock.acquire(blocking=False):return self.view()
        try:
            with self.data_lock:
                # Manual retry may bypass ordinary polling throttle, never 429 backoff.
                rate_limited=self.error and self.error["http_status"]==429
                if now()<self.retry_at and (not force or rate_limited or now()-self.last_attempt<5000):
                    return self.view_unlocked()
            try:
                pair=demo.credentials()
                identity_check(pair)
                demo.account_data(pair)  # signed GET /fapi/v3/account only
                demo.require_on()
                self.success()
            except Exception as exc:
                self.failure(exc)
        finally:
            self.lock.release()
        return self.view()

    def view_unlocked(self):
        # Called only with data_lock and probe lock already held. Cached result,
        # no network, no nested acquisition.
        return dict(state="error" if self.error else "verified" if self.last_ok and now()-self.last_ok<=FRESH_MS else "unchecked",
                    enabled=True,verified_ms=self.last_ok,attempt_ms=self.last_attempt,retry_ms=self.retry_at,
                    error=self.error,host=demo.HOST,read_only=True)
