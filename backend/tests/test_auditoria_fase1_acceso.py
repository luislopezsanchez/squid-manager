"""Auditoría 2026-12-24, ACC-2: el retraso tras un login fallido no ocupa hilos del pool compartido."""
import asyncio
import time
from types import SimpleNamespace as N

import anyio.to_thread
from fastapi import BackgroundTasks, HTTPException

from app.routes import auth as rutas_auth


class _DBFalsa:
    def query(self, *_a):  # login comprueba si la cuenta existe (ACC-4): aqui nunca
        return N(filter=lambda *_a: N(first=lambda: None))

    def add(self, *a):
        pass

    def commit(self):
        pass


def test_los_logins_fallidos_esperan_sin_ocupar_hilos(monkeypatch):
    monkeypatch.setattr(rutas_auth, "authenticate_admin", lambda *a: None)
    monkeypatch.setattr(rutas_auth.modules_service, "is_enabled", lambda *a, **k: False)
    monkeypatch.setattr(rutas_auth, "queue_notification", lambda *a, **k: None)
    monkeypatch.setattr(rutas_auth, "record_failed_login", lambda u: None)
    monkeypatch.setattr(rutas_auth, "failed_login_count", lambda u: 5)
    monkeypatch.setattr(rutas_auth, "login_attempts_exceeded", lambda u: False)
    monkeypatch.setattr(rutas_auth, "login_failure_delay", lambda n: 0.3)
    monkeypatch.setattr(rutas_auth, "_get_client_ip", lambda r: r.client.host)  # sin DNS de por medio

    async def muchos():
        anyio.to_thread.current_default_thread_limiter().total_tokens = 2   # pool diminuto a proposito

        async def uno(i):
            peticion = N(client=N(host=f"198.51.100.{i}"), headers={})
            try:
                await rutas_auth.login(request=peticion, background_tasks=BackgroundTasks(),
                                       form_data=N(username=f"u{i}", password="mala"), db=_DBFalsa())
            except HTTPException as e:
                return e.status_code
        return await asyncio.gather(*(uno(i) for i in range(20)))

    t = time.monotonic()
    codigos = asyncio.run(muchos())
    # Con time.sleep dentro del hilo serían 20 × 0,3 s / 2 hilos = 3 s; esperando en el event loop, ~0,3 s.
    assert codigos == [401] * 20
    assert time.monotonic() - t < 1.5
