"""Retry explicit, side-effect-free maintenance refusals from xPerfect."""
import asyncio
import time
import httpx


def refused(reply):
    try:
        return reply.status_code == 503 and reply.json().get('detail', {}).get('code') == 'maintenance'
    except (ValueError, AttributeError):
        return False


RETRY_SECONDS = 180


class Unavailable(httpx.TransportError):
    code = 'unavailable'

    def __init__(self):
        super().__init__('Update unavailable after 180 seconds; refused work is kept for recovery.')


def delay(reply):
    try:
        return max(.1, min(float(reply.headers.get('Retry-After', 2)), 30))
    except ValueError:
        return 2


def remaining(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise Unavailable()
    return left


def bounded_timeout(value, left):
    values = httpx.Timeout(value).as_dict()
    return httpx.Timeout(**{key: min(timeout, left / 4) if timeout is not None else left / 4
                            for key, timeout in values.items()})


class Client(httpx.Client):
    def request(self, *args, **kwargs):
        waiting = False
        deadline = time.monotonic() + RETRY_SECONDS
        timeout = kwargs.get('timeout', self.timeout)
        if timeout is not None and not isinstance(timeout, (httpx.Timeout, int, float, tuple)):
            timeout = self.timeout
        while True:
            left = remaining(deadline)
            # Bound each phase as well as the whole maintenance recovery loop.
            kwargs['timeout'] = bounded_timeout(timeout, left)
            try:
                reply = super().request(*args, **kwargs)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if not waiting:
                    raise
                time.sleep(min(2, remaining(deadline)))
                continue
            if not refused(reply):
                return reply
            waiting = True
            reply.close()
            time.sleep(min(delay(reply), remaining(deadline)))


class AsyncClient(httpx.AsyncClient):
    """Retry only a definite pre-admission refusal; do not replay an uncertain write."""
    async def request(self, *args, **kwargs):
        waiting = False
        deadline = time.monotonic() + RETRY_SECONDS
        timeout = kwargs.get('timeout', self.timeout)
        if timeout is not None and not isinstance(timeout, (httpx.Timeout, int, float, tuple)):
            timeout = self.timeout
        while True:
            left = remaining(deadline)
            # Bound each phase as well as the whole maintenance recovery loop.
            kwargs['timeout'] = bounded_timeout(timeout, left)
            try:
                reply = await super().request(*args, **kwargs)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if not waiting:
                    raise
                await asyncio.sleep(min(2, remaining(deadline)))
                continue
            if not refused(reply):
                return reply
            waiting = True
            await reply.aclose()
            await asyncio.sleep(min(delay(reply), remaining(deadline)))
