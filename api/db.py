"""
Conexiones a Postgres para el API.

Dos modos de conexión, según la RLS:

  * owner  (DATABASE_URL, rol `stalvi`, superusuario): salta la RLS. Se usa SOLO
    en los endpoints de auth (registro/login), que necesitan leer/escribir
    `profiles` sin sesión establecida todavía.
  * app    (APP_DATABASE_URL, rol `app_user`, NO superusuario): la RLS SÍ aplica.
    Se usa en todo endpoint autenticado; fija la identidad con
    `set_config('app.user_id', <uuid>, true)` para que `current_app_user()`
    resuelva. Es local a la transacción: al devolver la conexión al pool la
    identidad desaparece y no puede pasar a la petición de otro usuario.

Las conexiones salen de un pool por rol (psycopg_pool), en vez de abrir una
conexión nueva en cada petición. Tamaño con API_DB_POOL_MAX (por defecto 5).

En Supabase esto se sustituye por la conexión con el JWT de `authenticated`
(auth.uid()); el resto del esquema/RLS no cambia (ver supabase/README.md).
"""

from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from typing import Iterator

import psycopg
from dotenv import load_dotenv
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

load_dotenv()

_pools: dict[str, ConnectionPool] = {}
_lock = threading.Lock()


def _dsn(var: str) -> str:
    dsn = os.getenv(var)
    if not dsn:
        raise RuntimeError(f"{var} no está definida (ver .env).")
    return dsn


def _configure(conn: psycopg.Connection) -> None:
    register_vector(conn)
    conn.commit()  # register_vector consulta el catálogo: no dejar la transacción abierta


def _pool(var: str) -> ConnectionPool:
    with _lock:
        pool = _pools.get(var)
        if pool is None:
            pool = ConnectionPool(
                _dsn(var),
                min_size=1,
                max_size=int(os.getenv("API_DB_POOL_MAX", "5")),
                kwargs={"row_factory": dict_row},
                configure=_configure,
                timeout=10,
                name=var,
                open=True,
            )
            _pools[var] = pool
        return pool


def close_pools() -> None:
    """Cierra los pools (al apagar el API)."""
    with _lock:
        for pool in _pools.values():
            pool.close()
        _pools.clear()


@contextmanager
def owner_conn() -> Iterator[psycopg.Connection]:
    """Conexión como owner (salta RLS). Solo para registro/login."""
    with _pool("DATABASE_URL").connection() as conn:
        yield conn


@contextmanager
def app_conn(user_id: str) -> Iterator[psycopg.Connection]:
    """
    Conexión como app_user con la identidad de sesión fijada. La RLS aplica:
    el usuario solo ve/gestiona lo suyo. `user_id` viene del JWT verificado.
    """
    with _pool("APP_DATABASE_URL").connection() as conn:
        # true = local a la transacción. Tras un commit la identidad se pierde
        # y current_app_user() es NULL: la RLS no deja ver nada (falla cerrado).
        conn.execute("SELECT set_config('app.user_id', %s, true)", (str(user_id),))
        yield conn
