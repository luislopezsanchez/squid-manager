"""Auditoría 2026-12-24, DEP-5: sudoers ya no concede "conntrack -D -s *" sino un script que acepta una sola IP."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
SCRIPT = RAIZ / "squid" / "disconnect_client.sh"


def test_sudoers_no_concede_conntrack_con_comodin():
    s = (RAIZ / "install-nativo.sh").read_text(encoding="utf-8")
    assert "NOPASSWD: /usr/sbin/conntrack" not in s
    assert "NOPASSWD: /usr/local/lib/squidmanager/disconnect_client.sh *" in s
    assert 'install -o root -g root -m 755 "$INSTALL_DIR/squid/disconnect_client.sh"' in s


@pytest.mark.skipif(os.name == "nt" or not shutil.which("sh"), reason="necesita sh de Linux")
@pytest.mark.parametrize("args", [
    [], ["10.0.0.1", "-F"], ["10.0.0.1", "10.0.0.2"], ["0.0.0.0/0"], ["10.0.0.0/8"], ["-F"], ["x; id"], [""],
])
def test_rechaza_todo_lo_que_no_sea_una_ip(args):
    r = subprocess.run(["sh", str(SCRIPT), *args], capture_output=True, text=True)
    assert r.returncode == 2, r


@pytest.mark.skipif(os.name == "nt" or not shutil.which("sh"), reason="necesita sh de Linux")
@pytest.mark.parametrize("ip", ["192.168.1.50", "2001:db8::1"])
def test_acepta_una_ip(ip):
    r = subprocess.run(["sh", str(SCRIPT), ip], capture_output=True, text=True)
    assert r.returncode != 2   # 3 sin conntrack instalado; 0/1 (o falta de permiso) si lo esta
