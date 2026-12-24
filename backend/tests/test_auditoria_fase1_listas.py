"""Auditoría 2026-12-24, DAT-6: el ayudante de listas falla en abierto a propósito, y eso se avisa."""
from pathlib import Path

from app.services import anomaly_service as an

RAIZ = Path(__file__).resolve().parents[2]


def test_errores_nuevos_del_ayudante_generan_aviso(tmp_path, monkeypatch):
    log = tmp_path / "cache.log"
    log.write_text("squidmanager_domain_helper: error consultando el índice para 'viejo': x\n")
    monkeypatch.setattr(an, "_CACHE_LOG", str(log))
    monkeypatch.setattr(an, "_pos_cache_log", {"offset": None})

    assert an._detectar_fallo_listas() == []          # lo anterior al arranque no cuenta
    with open(log, "a") as f:
        f.write("2026/12/24 10:00:00| otra cosa\n")
    assert an._detectar_fallo_listas() == []
    with open(log, "a") as f:
        f.write("squidmanager_domain_helper: error consultando el índice para 'hagezi': database disk image is malformed\n" * 2)
    [(clave, asunto, mensaje)] = an._detectar_fallo_listas()
    assert clave == "listas:indice" and "2 errores" in mensaje and "NO bloquean" in mensaje
    assert an._detectar_fallo_listas() == []          # ya contados


def test_el_mensaje_del_ayudante_es_el_que_busca_el_detector():
    s = (RAIZ / "squid" / "domain_block_helper.py").read_text(encoding="utf-8")
    assert 'log_error(f"error consultando el índice para ' in s
    assert an._ERROR_LISTAS == "squidmanager_domain_helper: error consultando"
    assert 'f"squidmanager_domain_helper: {message}' in s
