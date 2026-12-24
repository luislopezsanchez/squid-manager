"""Auditoría 2026-12-24, DAT-4: restauración atómica con el backend parado; sin copia no se actualiza."""
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]


def _leer(rel):
    return (RAIZ / rel).read_text(encoding="utf-8")


def test_restauracion_atomica_y_con_el_backend_parado():
    s = _leer("restore-database.sh")
    assert 'gunzip -t "$ARCHIVO" ||' in s
    assert s.count("-v ON_ERROR_STOP=1 --single-transaction") == 2
    i = s.index("docker stop squidmgr-backend")
    assert i < s.index("trap 'docker start squidmgr-backend") < s.index("docker exec -i squidmgr-db psql", i)
    assert "systemctl stop squidmanager" in s and "trap 'systemctl start squidmanager' EXIT" in s


def test_sin_copia_no_se_actualiza_y_se_guarda_el_commit_anterior():
    d = _leer("upgrade-docker.sh")
    assert '"$SCRIPT_BACKUP" || { echo "ERROR: el backup de la base fallo; no se actualiza.' in d
    n = _leer("upgrade-nativo.sh")
    assert '"$INSTALL_DIR/backup-database.sh" || fail "El backup de la base fallo; no se actualiza.' in n
    for s, carpeta in ((d, "$PROJECT_DIR"), (n, "$INSTALL_DIR")):
        assert s.index('_ANTERIOR="$(') < s.index('reset --hard --quiet "$DESTINO"')
        assert f'echo "$_ANTERIOR" > "{carpeta}/.commit_anterior"' in s
    assert ".commit_anterior" in _leer(".gitignore")


def test_makefile_usa_los_scripts_que_leen_el_env():
    m = _leer("Makefile")
    assert "\t./backup-database.sh\n" in m and '\t./restore-database.sh "$(FILE)"\n' in m
    assert "pg_dump -U squid squidmanager" not in m
    assert "umask 077" in _leer("backup-database.sh")
