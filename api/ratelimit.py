"""
Límite de peticiones en memoria (ventana deslizante).

Basta para la beta: un único proceso uvicorn detrás de Caddy. Con varios
workers cada uno llevaría su propia cuenta y el límite real se multiplicaría.

La IP es la del cliente real porque uvicorn arranca con --proxy-headers y
--forwarded-allow-ips 127.0.0.1 (solo se fía del X-Forwarded-For de Caddy).
Se desactiva con API_RATE_LIMIT=0 (pruebas).
"""

from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque
from typing import Callable

from fastapi import HTTPException, Request, status


class SlidingWindow:
    def __init__(self, limit: int, seconds: float):
        self.limit = limit
        self.seconds = seconds
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, now: float | None = None) -> float | None:
        """Apunta una petición. Devuelve None si cabe o los segundos a esperar."""
        now = time.monotonic() if now is None else now
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= now - self.seconds:
                q.popleft()
            if len(q) >= self.limit:
                return q[0] + self.seconds - now
            q.append(now)
            if len(self._hits) > 10_000:  # no crecer sin límite con IPs de paso
                for k in [k for k, v in self._hits.items() if not v]:
                    del self._hits[k]
            return None

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


def enabled() -> bool:
    return os.getenv("API_RATE_LIMIT", "1") != "0"


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "?"


def limiter(name: str, limit: int, seconds: float) -> tuple[SlidingWindow, Callable]:
    """Devuelve la ventana y una función check(key) que lanza 429 si se pasa."""
    window = SlidingWindow(limit, seconds)

    def check(key: str) -> None:
        if not enabled():
            return
        wait = window.hit(f"{name}:{key}")
        if wait is not None:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "Demasiadas peticiones, espera un momento",
                headers={"Retry-After": str(max(1, int(wait + 0.999)))},
            )

    return window, check


# Login/registro por IP: frena la fuerza bruta de contraseñas y de códigos.
auth_window, check_auth = limiter("auth", 10, 60)
register_window, check_register = limiter("register", 5, 3600)
# Por usuario: todo lo autenticado; la búsqueda aparte porque embebe la query (CPU).
search_window, check_search = limiter("search", 60, 60)
user_window, check_user = limiter("user", 120, 60)
# Portada pública por IP.
public_window, check_public = limiter("public", 30, 60)

ALL = [auth_window, register_window, search_window, user_window, public_window]


def reset_all() -> None:
    for w in ALL:
        w.reset()
