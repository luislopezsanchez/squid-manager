"""Auditoría 2026-12-24, DEP-6 y PRI-1 en el instalador nativo."""
from pathlib import Path

S = (Path(__file__).resolve().parents[2] / "install-nativo.sh").read_text(encoding="utf-8")


def test_nodesource_sin_curl_bash_y_con_huella_fijada():
    assert "| bash -" not in S
    assert '_NS_HUELLA="6F71F525282841EEDAF851B42F59B5F99B1BE0B4"' in S
    assert "signed-by=/usr/share/keyrings/nodesource.gpg" in S


def test_npm10_verificado_por_hash():
    assert '_NPM10_SHA512="iriPEPIkoMYUy3F6f3wwSZAU93E0Eg6cHwIR6jzzOXWSy+SD/rOODEs74cVONHKSx2obXtuUoyidVEhISrisgQ=="' in S
    i = S.index("npm-10.9.2.tgz")
    assert S.index("openssl dgst -sha512", i) < S.index('tar xzf "$_NPM10_DIR/npm.tgz"', i)


def test_el_panel_se_compila_como_nobody_con_npm_ci():
    assert 'COMO_NOBODY=(runuser -u nobody --' in S
    assert '"${COMO_NOBODY[@]}" "${NPM_CMD[@]}" ci ' in S
    assert '"${COMO_NOBODY[@]}" "${NPM_CMD[@]}" run build' in S
    assert '" install --silent' not in S
    assert 'chown -R root:root "$INSTALL_DIR/frontend/dist"' in S


def test_contacto_no_envia_a_nadie_por_defecto():
    assert 'CONTACT_EMAIL=""' in S and "networkingenier" not in S
