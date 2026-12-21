"""Los sembradores de la guía (`scripts/guia/`) siguen corriendo con la regla del ADR 0033: sobre
la base de pruebas y con el bucket en memoria, la demo entera (`sembrar_demo`, que llama a
`sembrar_cortes` y este a `sembrar_facturas`) termina sin error, y todo comprobante que deja es
de un proveedor validado con un pedido emitido de su empresa. La guía no se regenera aquí."""

import importlib
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import archivos

GUIA = Path(__file__).resolve().parents[1] / "scripts" / "guia"


class _AlBucketEnMemoria:
    """Lo que el sembrador usa para el PUT del navegador a la URL firmada: aquí lo recibe el
    bucket en memoria."""

    def __init__(self, bucket):
        self._bucket = bucket

    def open(self, peticion):
        cabeceras = {nombre.title(): valor for nombre, valor in peticion.header_items()}
        self._bucket.subir(peticion.full_url, peticion.data, cabeceras)
        return SimpleNamespace(read=lambda: b"")


@pytest.fixture
def sembrar_demo(monkeypatch, archivos_en_memoria):
    """El módulo `sembrar_demo`, listo para sembrar sobre la base de pruebas: su revisión del
    nombre de la base ve uno que termina en «demo», y lo que sube va al bucket en memoria. Lo que
    cambia al importarse (el almacenamiento a la hora de verdad) se deshace al terminar."""
    monkeypatch.syspath_prepend(str(GUIA))
    monkeypatch.setattr(archivos, "_almacenamiento", archivos._almacenamiento)
    for nombre in ("sembrar_demo", "sembrar_cortes", "sembrar_facturas"):
        monkeypatch.delitem(sys.modules, nombre, raising=False)
    modulo = importlib.import_module("sembrar_demo")
    monkeypatch.setattr(
        modulo, "settings", SimpleNamespace(DATABASES={"default": {"NAME": "co_pruebas_demo"}})
    )
    monkeypatch.setattr(modulo, "_sin_proxy", _AlBucketEnMemoria(archivos_en_memoria))
    return modulo


def _leido(comprobante):
    from cfdi import lector

    return lector.leer(archivos.leer(comprobante.xml))


@pytest.mark.django_db
def test_la_demo_siembra_sus_facturas_y_todas_cumplen_la_regla(sembrar_demo, client, monkeypatch):
    from compras import proveedores
    from compras.models import Comprobante

    sembrar_demo.sembrar()

    comprobantes = list(Comprobante.objects.select_related("empresa"))
    assert comprobantes
    # Ninguno de un emisor que no sea proveedor validado con pedido de esa empresa.
    assert [
        (c.empresa.rfc, c.rfc_emisor)
        for c in comprobantes
        if not proveedores.permite(c.empresa.rfc, c.rfc_emisor)
    ] == []
    # Su receptor es la empresa inventada de la demo, con su RFC inventado, en la base y en el XML.
    assert {c.empresa.rfc for c in comprobantes} == {"IZA190202CD3"}
    leidos = {(x.rfc_receptor, x.nombre_receptor) for x in map(_leido, comprobantes)}
    assert leidos == {("IZA190202CD3", "INMOBILIARIA ZAFIRO")}
    # Y quedan en la bandeja del administrador.
    from django.contrib.auth import get_user_model
    from django.urls import reverse

    from tests.elementos import elementos

    usuarios = get_user_model().objects
    client.force_login(usuarios.get(username="administrador"))
    pagina = client.get(reverse("compras:facturas"), {"pestana": "por_ligar"})
    assert pagina.status_code == 200
    assert elementos(pagina.text, "[data-factura]")

    # El guion de las tomas arma su lista sobre esa base, y cada toma de la bandeja y de subir
    # facturas abre: ya no llama a «Registrar como proveedor» ni a los emisores sin registrar.
    monkeypatch.setenv("DJANGO_ALLOW_ASYNC_UNSAFE", "true")
    monkeypatch.delitem(sys.modules, "capturas", raising=False)
    tomas = importlib.import_module("capturas").tomas()
    de_facturas = [t for t in tomas if t.url.startswith(reverse("compras:facturas"))]
    assert len(de_facturas) > 1
    for toma in de_facturas:
        client.force_login(usuarios.get(username=toma.usuario))
        assert client.get(toma.url).status_code == 200, toma.url
