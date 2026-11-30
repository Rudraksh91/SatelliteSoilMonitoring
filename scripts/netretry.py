"""Retry flaky network calls (a single TLS timeout must not cost a whole day's decision).
Retries only errors that can be temporary: timeouts, connection problems, HTTP 5xx and 429. A real client error (404, 401...)
is raised at once, because asking again cannot fix it."""
import time


def is_temporary(exc):
    code = getattr(exc, "code", None) or getattr(getattr(exc, "response", None), "status_code", None)
    if isinstance(code, int):
        return code >= 500 or code == 429
    return True            # no status code: timeout, DNS, TLS handshake, connection reset...


def retry(fn, tries=4, delay=3.0, what="request", sleep=time.sleep, log=print):
    """Call fn() up to `tries` times with waits of delay, 2*delay, 4*delay... between attempts."""
    for attempt in range(1, tries + 1):
        try:
            return fn()
        except Exception as exc:
            if attempt == tries or not is_temporary(exc):
                raise
            wait = delay * 2 ** (attempt - 1)
            log(f"::notice::{what} failed ({str(exc)[:100]}); retry {attempt}/{tries - 1} in {wait:.0f}s")
            sleep(wait)
