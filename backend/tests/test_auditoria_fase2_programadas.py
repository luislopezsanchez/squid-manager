"""Auditoría 2026-12-24, OBS-2: los instaladores programan el backup y la purga de la auditoría."""
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]


def test_docker_programa_backup_y_purga():
    s = (RAIZ / "install.sh").read_text(encoding="utf-8")
    assert "/etc/cron.d/squidmanager" in s and "[ ! -e /etc/cron.d/squidmanager ]" in s
    assert "/usr/local/lib/squidmanager/backup-database.sh" in s and "scripts.purge_audit_log" in s


def test_nativo_programa_backup_y_purga_sin_ejecutar_el_checkout_como_root():
    s = (RAIZ / "install-nativo.sh").read_text(encoding="utf-8")
    assert '"$INSTALL_DIR/backup-database.sh" /usr/local/lib/squidmanager/backup-database.sh' in s
    linea = next(l for l in s.splitlines() if "scripts.purge_audit_log" in l and l.startswith("0 3 1"))
    assert linea.split()[5] == "${APP_USER}"          # la purga corre como el usuario de la aplicación, no root
