"""La CSP deja al navegador subir y ver las fotos del bucket (y nada más de fuera)."""

import json
import os
import subprocess
import sys

from django.conf import settings


def _csp_con(**entorno: str) -> dict:
    resultado = subprocess.run(
        [
            sys.executable,
            "-c",
            "import django, json; django.setup(); from django.conf import settings; "
            "print(json.dumps(settings.SECURE_CSP))",
        ],
        cwd=settings.BASE_DIR,
        env={**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings", **entorno},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert resultado.returncode == 0, resultado.stderr
    return json.loads(resultado.stdout)


def test_el_origen_del_bucket_entra_en_img_src_y_connect_src():
    csp = _csp_con(R2_ENDPOINT_URL="https://0123abcd.r2.cloudflarestorage.com")

    assert "https://0123abcd.r2.cloudflarestorage.com" in csp["img-src"]
    assert "https://0123abcd.r2.cloudflarestorage.com" in csp["connect-src"]
    assert csp["script-src"] == ["'self'"]


def test_el_s3_local_entra_con_su_puerto():
    csp = _csp_con(R2_ENDPOINT_URL="http://127.0.0.1:8333")

    assert "http://127.0.0.1:8333" in csp["connect-src"]


def test_sin_bucket_solo_el_propio_origen():
    csp = _csp_con(R2_ENDPOINT_URL="")

    assert csp["connect-src"] == ["'self'"]
