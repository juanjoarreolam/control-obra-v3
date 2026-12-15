"""El contrato entre la app y el script del SAT: `sat` no importa `compras` (corre en otra cuenta,
sin Django), así que cada lado escribe su parte. Aquí, donde se pueden importar los dos, se
comparan: un cambio de un solo lado deja al script enviando lo que la entrada ya no acepta."""

import json
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import requests
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse

from compras import empresas, facturas, token_del_script
from compras.models import Comprobante
from compras.tests.cfdis import EMISOR, RECEPTOR, xml
from obras.tests.utiles import crear_administrador
from sat import servicios, subida
from sat.configuracion import Configuracion, Empresa
from sat.descarga import Registro
from sat.tests.dobles import RelojSimulado
from tests.proveedores_validados import proveedor_validado


def test_el_script_envia_a_la_entrada_lo_que_ella_acepta():
    # 20 caben en los 60 s del servidor; 50 no (el 502 de las corridas del 14 y 15 dic).
    assert subida.POR_ENVIO == facturas.COMPROBANTES_POR_SUBIDA == 20
    assert reverse("compras:entrada_del_script") == servicios.ENTRADA


def test_el_script_conoce_cada_resultado_que_la_entrada_contesta():
    # «Guardada sin mostrar» ya no existe (ADR 0033): lo que no cumple la regla no se guarda.
    assert list(facturas.QuePaso.values) == ["nueva", "repetida", "rechazada", "por_reintentar"]
    assert list(subida.QUE_PASO) == list(facturas.QuePaso.values)
    # Y lo anota con el mismo nombre que la subida a mano.
    assert [uno for uno, _ in subida.QUE_PASO.values()] == [
        que.label.lower() for que in facturas.QuePaso
    ]
    # Y reenvía el resultado con que la app dice que no guardó nada y vale la pena reintentar
    # (lo que pasa con él, en la prueba siguiente).
    assert set(subida.SE_REINTENTAN) == {facturas.QuePaso.POR_REINTENTAR.value}


OBRA = "OBR180922LM7"  # una empresa del script que aún no está en la app


def _por_la_entrada(envios: list[list[str]]):
    """Lo que `requests.post` haría, pero contra la entrada de verdad: anota los nombres de cada
    envío y devuelve lo que la entrada contesta, como le llega al script."""
    cliente = Client(enforce_csrf_checks=True)

    def enviar(url, *, headers, files, timeout, allow_redirects):
        envios.append([nombre for _, (nombre, _, _) in files])
        archivos = [
            SimpleUploadedFile(nombre, contenido, content_type=tipo)
            for _, (nombre, contenido, tipo) in files
        ]
        contesta = cliente.post(urlsplit(url).path, {"xml": archivos}, headers=headers)
        return _respuesta(contesta.status_code, contesta.json())

    return enviar


@pytest.mark.django_db
def test_lo_que_la_entrada_deja_por_reintentar_el_script_lo_reenvia_hasta_que_entra(
    tmp_path, archivos_en_memoria
):
    """La entrada deja por reintentar la factura de un receptor que no es empresa suya, y el
    script no la da por entregada: la reenvía y entra en cuanto se da de alta. La revisión de la
    instalación ve las mismas empresas que la entrada."""
    admin = crear_administrador()
    demo = empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc=RECEPTOR)
    proveedor_validado(demo, EMISOR, "María Rosales Gómez", quien=admin)
    token = token_del_script.generar(admin)
    archivo = tmp_path / "archivo"
    archivo.mkdir()
    (archivo / "A1532.xml").write_bytes(xml("ingreso"))
    de_obra = xml("ingreso", uuid="a7d2e4b9-1c3f-4e6a-8b5d-2f9c0e1a4b73", receptor=OBRA)
    (archivo / "O1.xml").write_bytes(de_obra)
    configuracion = Configuracion(
        carpeta=tmp_path,
        app="https://obra.example.com",
        aviso=tmp_path / "aviso.json",
        empresas=(
            Empresa("COD", RECEPTOR, Path("COD.cer"), Path("COD.key"), date(2026, 10, 1)),
            Empresa("OBRA", OBRA, Path("OBRA.cer"), Path("OBRA.key"), date(2026, 10, 20)),
        ),
    )
    envios = []
    app = servicios.AppPorHttp(
        configuracion.app,
        leer_contrasena=lambda servicio, usuario: token,
        enviar=_por_la_entrada(envios),
    )
    registro = Registro(tmp_path / "registro.txt", RelojSimulado(datetime(2026, 11, 10, 2, 17)))

    assert app.probar() == {RECEPTOR}
    sin_alta = subida.subir(configuracion, app=app, registro=registro)
    obra_civil = empresas.dar_de_alta(admin, "Obra Civil del Norte", clave="OBRA", rfc=OBRA)
    proveedor_validado(obra_civil, EMISOR, quien=admin)
    assert app.probar() == {RECEPTOR, OBRA}
    con_alta, despues = (subida.subir(configuracion, app=app, registro=registro) for _ in range(2))

    assert (sin_alta.entregadas, sin_alta.por_subir) == ({"COD": 1}, {"OBRA": 1})
    assert (con_alta.entregadas, con_alta.por_subir, con_alta.fallas) == ({"OBRA": 1}, {}, [])
    assert (despues.entregadas, despues.por_subir) == ({}, {})
    # La de la empresa sin alta cuenta por reintentar en su clave, y ya no tras el alta.
    assert (sin_alta.por_reintentar, sin_alta.fallas) == ({"OBRA": 1}, [])
    assert con_alta.por_reintentar["OBRA"] == 0
    assert envios == [[], ["A1532.xml", "O1.xml"], [], ["O1.xml"]]
    assert json.loads((tmp_path / "entregadas.json").read_text(encoding="utf-8")) == {
        "A1532.xml": "nueva",
        "O1.xml": "nueva",
    }
    assert Comprobante.objects.count() == 2


def _respuesta(estado: int, datos: dict) -> requests.Response:
    """Lo que contesta la entrada, como le llega al script."""
    respuesta = requests.Response()
    respuesta.status_code = estado
    respuesta._content = json.dumps(datos).encode()
    return respuesta


# La entrada contesta sin 200 lo que no guardó y vale la pena reenviar: 400 (un envío sin
# archivos o de más de `COMPROBANTES_POR_SUBIDA`) y 503 (el almacenamiento falló: no guardó
# ninguna, `compras/tests/test_entrada_del_script.py`). 500 y 502: la app falló, o gunicorn cortó
# el envío (`gunicorn.conf.py`). Solo el 401 dice que el token ya no sirve.
@pytest.mark.parametrize("estado", [400, 500, 502, 503])
def test_el_script_reenvia_la_noche_siguiente_lo_que_la_entrada_contesto_sin_200(tmp_path, estado):
    archivo = tmp_path / "archivo"
    archivo.mkdir()
    (archivo / "A1532.xml").write_bytes(xml("ingreso"))
    (archivo / "NC88.xml").write_bytes(xml("egreso"))
    demo = Empresa("COD", RECEPTOR, Path("COD.cer"), Path("COD.key"), date(2026, 10, 1))
    configuracion = Configuracion(
        carpeta=tmp_path,
        app="https://obra.example.com",
        aviso=tmp_path / "aviso.json",
        empresas=(demo,),
    )
    contesta = [
        _respuesta(estado, {"error": "No se guardó ninguna factura de esta subida."}),
        _respuesta(
            200,
            {
                "resultados": [
                    {"archivo": "A1532.xml", "que_paso": "nueva", "motivo": "", "uuid": "U1"},
                    {"archivo": "NC88.xml", "que_paso": "nueva", "motivo": "", "uuid": "U2"},
                ]
            },
        ),
    ]
    envios = []

    def enviar(url, *, headers, files, timeout, allow_redirects):
        envios.append([nombre for _, (nombre, _, _) in files])
        return contesta.pop(0)

    app = servicios.AppPorHttp(
        configuracion.app,
        leer_contrasena=lambda servicio, usuario: "tok-4Qz8Lm2Rv7Xw",
        enviar=enviar,
    )
    registro = Registro(tmp_path / "registro.txt", RelojSimulado(datetime(2026, 11, 10, 2, 17)))

    sin_200, con_200, despues = (
        subida.subir(configuracion, app=app, registro=registro) for _ in range(3)
    )

    assert (sin_200.entregadas, sin_200.por_subir, sin_200.token_rechazado) == (
        {},
        {"COD": 2},
        False,
    )
    assert sin_200.fallas == [
        f"la app no respondió (contestó {estado}: No se guardó ninguna factura de esta subida.); "
        "quedan 2 facturas por subir para la corrida siguiente."
    ]
    # La corrida siguiente las reenvía; ya contestadas con 200, no (control).
    assert envios == [["A1532.xml", "NC88.xml"]] * 2
    assert (con_200.entregadas, con_200.por_subir, con_200.fallas) == ({"COD": 2}, {}, [])
    assert (despues.entregadas, despues.por_subir) == ({}, {})
