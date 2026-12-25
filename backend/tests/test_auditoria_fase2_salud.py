"""Auditoría 2026-12-24, OBS-1: /health deja de responder «ok» con la BD caída o un hilo de fondo muerto."""
import asyncio
import json
import threading

from app import main


def _salud(monkeypatch, error_bd=None, esperados=()):
    monkeypatch.setattr(main, "_comprobar_bd", lambda: error_bd)
    monkeypatch.setattr(main, "_hilos_esperados", set(esperados))
    r = asyncio.run(main.health())
    if isinstance(r, dict):
        return 200, r
    return r.status_code, json.loads(r.body)


def test_todo_bien(monkeypatch):
    vivo = threading.Thread(target=threading.Event().wait, args=(5,), name="quota-tracker", daemon=True)
    vivo.start()
    codigo, cuerpo = _salud(monkeypatch, esperados=["quota-tracker"])
    assert codigo == 200 and cuerpo["status"] == "ok"


def test_bd_caida(monkeypatch):
    codigo, cuerpo = _salud(monkeypatch, error_bd="OperationalError")
    assert codigo == 503 and cuerpo["base_de_datos"] == "OperationalError"


def test_hilo_caido(monkeypatch):
    codigo, cuerpo = _salud(monkeypatch, esperados=["rollup-service-que-no-existe"])
    assert codigo == 503 and cuerpo["hilos_caidos"] == ["rollup-service-que-no-existe"]
