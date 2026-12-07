"""F9: secreto obligatorio, invitación, rate limit, CORS, pool y ahorro por envase."""
import os
import subprocess
import sys
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from api import compare, ratelimit
from api.db import app_conn, owner_conn
from api.main import app

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))


@pytest.fixture
def http(monkeypatch):
    monkeypatch.setenv("API_INVITE_CODES", "amigos-2026, otro")
    ratelimit.reset_all()
    with TestClient(app) as client:
        yield client
    ratelimit.reset_all()


def _drop(email):
    with owner_conn() as conn:
        conn.execute("DELETE FROM profiles WHERE email = %s", (email,))


def test_sin_secreto_no_arranca():
    env = {**os.environ, "API_JWT_SECRET": "corto"}
    # Sin .env del directorio: se ejecuta desde /tmp con el repo en el path.
    out = subprocess.run([sys.executable, "-c", "import api.auth"], cwd="/tmp",
                         env={**env, "PYTHONPATH": ROOT}, capture_output=True, text=True)
    assert out.returncode != 0 and "API_JWT_SECRET" in out.stderr


def test_registro_exige_invitacion(http):
    email = f"f9-{uuid4().hex[:8]}@example.com"
    body = {"email": email, "password": "clave-larga-1"}
    try:
        assert http.post("/auth/register", json={**body, "invite_code": "nope"}).status_code == 403
        r = http.post("/auth/register", json={**body, "invite_code": " otro "})
        assert r.status_code == 201, r.text
        assert http.post("/auth/login", json=body).status_code == 200
    finally:
        _drop(email)


def test_registro_cerrado_sin_codigos(http, monkeypatch):
    monkeypatch.setenv("API_INVITE_CODES", "")
    r = http.post("/auth/register", json={"email": "x@example.com", "password": "clave-larga-1",
                                          "invite_code": ""})
    assert r.status_code == 422  # el código es obligatorio
    r = http.post("/auth/register", json={"email": "x@example.com", "password": "clave-larga-1",
                                          "invite_code": "lo-que-sea"})
    assert r.status_code == 403


def test_login_limitado_por_ip(http):
    body = {"email": "nadie@example.com", "password": "mala"}
    codes = [http.post("/auth/login", json=body).status_code for _ in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429


def test_ventana_deslizante():
    w = ratelimit.SlidingWindow(2, 10)
    assert w.hit("a", 0) is None and w.hit("a", 1) is None
    assert w.hit("a", 2) == pytest.approx(8)
    assert w.hit("b", 2) is None
    assert w.hit("a", 10.5) is None


def test_cors_solo_origenes_permitidos(http):
    ok = http.options("/health", headers={"Origin": "http://localhost:8081",
                                          "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:8081"
    bad = http.options("/health", headers={"Origin": "https://malo.example",
                                           "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in bad.headers


def test_identidad_no_sobrevive_a_la_transaccion():
    user = str(uuid4())
    with app_conn(user) as conn:
        assert conn.execute("SELECT current_setting('app.user_id', true) AS u").fetchone()["u"] == user
    # La misma conexión del pool, ya devuelta: la identidad no sigue ahí.
    with app_conn(str(uuid4())) as conn:
        conn.commit()
        assert conn.execute("SELECT current_setting('app.user_id', true) AS u").fetchone()["u"] in ("", None)


def _offer(pid, name, market, price, ppu, unit):
    return compare.Offer.from_row({"id": pid, "name": name, "supermarket": market, "price": price,
                                   "price_per_unit": ppu, "unit": unit})


def test_ahorro_por_envase():
    leche = _offer("m1", "Leche 1 L", "mercadona", 1.20, 1.20, "L")
    pack6 = _offer("m6", "Leche 6 x 1 L", "consum", 6.60, 1.10, "L")
    aldi = _offer("a", "Leche 1 L", "aldi", 1.10, 1.10, "L")
    rel = compare.Relations()
    # Solo el pack de 6: más barato por litro, pero no ahorras 2 × 0,10 € comprando 6 l.
    s = compare._suggestion(leche, 2, [(pack6, "identico")], rel)
    assert s["id"] == "m6" and s["saving"] is None and s["unit_saving_pct"] == 8
    # Con un envase parecido al mismo €/l gana el que ahorra euros de verdad.
    s = compare._suggestion(leche, 2, [(pack6, "identico"), (aldi, "equivalente")], rel)
    assert s["id"] == "a" and s["saving"] == 0.20
    # 1 l frente a 1,2 l más barato por litro pero más caro por envase: sin euros.
    grande = _offer("g", "Leche 1,2 L", "dia", 1.30, 1.0833, "L")
    s = compare._suggestion(leche, 1, [(grande, "equivalente")], rel)
    assert s["saving"] is None
