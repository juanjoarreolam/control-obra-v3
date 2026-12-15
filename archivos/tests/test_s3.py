"""El almacenamiento S3 contra el S3 local de Docker (README, «Fotos en local»).

Se salta si `R2_ENDPOINT_URL` no apunta a 127.0.0.1 o localhost (nunca corre contra R2 ni en CI)
o si el contenedor no responde.
"""

import logging
import socket
import urllib.error
import urllib.request
from urllib.parse import urlsplit

import pytest
from botocore.stub import Stubber
from django.conf import settings

import archivos


def _s3_local() -> str | None:
    """Por qué saltarse, o None si el S3 local está arriba."""
    destino = urlsplit(settings.R2_ENDPOINT_URL)
    if destino.hostname not in {"127.0.0.1", "localhost"}:
        return "sin S3 local (R2_ENDPOINT_URL)"
    try:
        socket.create_connection((destino.hostname, destino.port or 80), timeout=1).close()
    except OSError:
        return f"el S3 local no responde en {settings.R2_ENDPOINT_URL}"
    return None


_RAZON = _s3_local()
pytestmark = pytest.mark.skipif(_RAZON is not None, reason=_RAZON or "")

FOTO = b"\xff\xd8\xff una foto de la remision"


def _pedir(url, metodo="GET", datos=None, cabeceras=None):
    peticion = urllib.request.Request(url, data=datos, method=metodo, headers=cabeceras or {})
    with urllib.request.urlopen(peticion, timeout=10) as respuesta:
        return respuesta.status, respuesta.read()


def test_la_foto_sube_con_la_url_firmada_y_se_ve_con_la_de_descarga():
    subida = archivos.subida("fotos/pruebas/", "image/jpeg", len(FOTO))
    assert subida.url.startswith(f"{settings.R2_ENDPOINT_URL}/{settings.R2_BUCKET}/fotos/")

    estado, _ = _pedir(subida.url, "PUT", FOTO, subida.cabeceras)
    clave = archivos.confirmar(subida.ficha, "fotos/pruebas/")

    assert estado == 200
    assert _pedir(archivos.url(clave)) == (200, FOTO)


def test_sin_subir_no_se_confirma():
    subida = archivos.subida("fotos/pruebas/", "image/jpeg", len(FOTO))

    with pytest.raises(archivos.ArchivoRechazado):
        archivos.confirmar(subida.ficha, "fotos/pruebas/")


def test_el_bucket_rechaza_otro_tipo_que_el_firmado():
    subida = archivos.subida("fotos/pruebas/", "image/jpeg", len(FOTO))

    with pytest.raises(urllib.error.HTTPError):
        _pedir(subida.url, "PUT", FOTO, {"Content-Type": "text/html"})


def test_el_servidor_guarda_y_lee_bytes():
    datos = b"%PDF-1.7 una estimacion emitida"

    clave = archivos.guardar("estimaciones/pruebas/", datos, "application/pdf")

    assert archivos.leer(clave) == datos
    assert archivos.tamano(clave) == len(datos)
    assert _pedir(archivos.url(clave)) == (200, datos)


def test_lo_que_no_esta_en_el_bucket_no_se_lee():
    with pytest.raises(archivos.ArchivoInexistente):
        archivos.leer("estimaciones/pruebas/no-existe.pdf")
    with pytest.raises(archivos.ArchivoInexistente):
        archivos.tamano("estimaciones/pruebas/no-existe.pdf")


XML = b"<factura/>"


def _avisos(caplog):
    return [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_borrar_quita_el_objeto_del_bucket():
    clave = archivos.guardar("facturas/pruebas/", XML, "application/xml")
    assert archivos.leer(clave) == XML
    descarga = archivos.url(clave)

    archivos.borrar(clave)

    with pytest.raises(archivos.ArchivoInexistente):
        archivos.leer(clave)
    with pytest.raises(urllib.error.HTTPError) as respuesta:
        _pedir(descarga)
    assert respuesta.value.code == 404


def test_borrar_una_clave_que_nunca_se_guardo_no_truena_ni_avisa(caplog):
    caplog.set_level(logging.DEBUG)

    archivos.borrar("facturas/pruebas/nunca-existio.xml")

    assert _avisos(caplog) == []


def test_si_el_bucket_falla_al_borrar_avisa_y_el_objeto_sigue(caplog):
    clave = archivos.guardar("facturas/pruebas/", XML, "application/xml")
    s3 = archivos._almacenamiento()

    with Stubber(s3.cliente) as stub:
        stub.add_client_error(
            "delete_object", service_error_code="InternalError", http_status_code=500
        )
        archivos.borrar(clave)

    [aviso] = _avisos(caplog)
    assert aviso.getMessage() == f"No se pudo borrar del bucket: {clave}"
    assert archivos.leer(clave) == XML
    archivos.borrar(clave)
