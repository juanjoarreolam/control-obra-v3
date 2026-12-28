"""El token y la entrada del script de descarga (ADR 0025): el script sube facturas sin la sesión
de nadie, con un token que solo sirve para eso. El administrador lo genera, regenera y revoca en
«Subir facturas»; el script lo manda en la cabecera `Authorization: Bearer …`."""

import gc
import os
import re
import secrets
import subprocess
import sys
import weakref
from datetime import datetime
from html import unescape
from zoneinfo import ZoneInfo

import pytest
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse

import archivos
from archivos import turno
from cfdi import lector
from compras import empresas, facturas
from compras.models import Comprobante, TokenDelScript
from compras.tests.cfdis import EMISOR, RECEPTOR, en_zip, facturas_distintas, xml
from compras.tests.utiles import arboleda
from cuentas import usuarios
from cuentas.models import Cambio
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from tests.elementos import elemento, elementos
from tests.proveedores_validados import proveedor_validado

pytestmark = pytest.mark.django_db

CENTRO = ZoneInfo("America/Mexico_City")
INGRESO = xml("ingreso")
SUBIR = "compras:subir_facturas"
GENERAR = "compras:generar_token_del_script"
REVOCAR = "compras:revocar_token_del_script"
ENTRADA = "compras:entrada_del_script"


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def demo(admin):
    demo = empresas.dar_de_alta(admin, "Constructora Obra Demo", clave="COD", rfc=RECEPTOR)
    proveedor_validado(demo, EMISOR, "María Rosales Gómez", quien=admin)


@pytest.fixture
def script():
    """El script: sin sesión ni cookie de la protección de formularios."""
    return Client(enforce_csrf_checks=True)


def _texto(html: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


def _xml(nombre: str, contenido: bytes) -> SimpleUploadedFile:
    return SimpleUploadedFile(nombre, contenido, content_type="text/xml")


def _generar(client) -> str:
    """Genera (o regenera) el token en «Subir facturas» y lo copia de la pantalla."""
    return _texto(elemento(client.post(reverse(GENERAR)).text, "#token-nuevo"))


def _vigente(client) -> str:
    """Lo que «Subir facturas» dice del token vigente."""
    return _texto(elemento(client.get(reverse(SUBIR)).text, "[data-token-vigente]"))


def _subir(script, token: str | None, *archivos: tuple[str, bytes], **extra):
    """Lo que manda el script: los archivos en `xml` y, si hay, el token en la cabecera."""
    cabeceras = {} if token is None else {"Authorization": f"Bearer {token}"}
    datos = {"xml": [_xml(nombre, contenido) for nombre, contenido in archivos]}
    return script.post(reverse(ENTRADA), datos, headers=cabeceras, **extra)


def test_el_token_recien_generado_se_ve_una_sola_vez_y_de_el_queda_solo_su_huella(
    client, script, admin, demo, archivos_en_memoria
):
    client.force_login(admin)

    respuesta = client.post(reverse(GENERAR))

    token = _texto(elemento(respuesta.text, "#token-nuevo"))
    assert len(token) >= 40
    assert "no-store" in respuesta["Cache-Control"]
    # Desde la página del token recién generado, subir sube: no vuelve a generar.
    assert f'action="{reverse(SUBIR)}"' in elemento(respuesta.text, "#subir-facturas")
    # Al recargar ya no está, aunque la pantalla sí dice que hay uno (control).
    recargada = client.get(reverse(SUBIR)).text
    assert not elementos(recargada, "#token-nuevo")
    assert token not in recargada
    assert _texto(elemento(recargada, "[data-token-vigente]")).startswith("Generado el")
    # Ni el token ni el historial guardan el valor.
    assert TokenDelScript.objects.count() == 1
    assert token not in str(list(TokenDelScript.objects.values()))
    assert token not in str(list(Cambio.objects.values()))
    # Y el que se mostró es el que sirve: el script sube con él (control).
    assert _subir(script, token, ("A1532.xml", INGRESO)).status_code == 200


# ADR 0004: el token lo maneja el administrador («Subir facturas»), que no se reparte entre roles.


def test_sin_la_facultad_de_subir_facturas_no_se_genera_ni_se_revoca_el_token(
    client, script, admin, demo, archivos_en_memoria
):
    client.force_login(admin)
    token = _generar(client)
    g = arboleda()
    en_todas = crear_usuario("direccion-en-todas")
    asignar(en_todas, "direccion")  # dirección en todas las obras, incluidas las futuras
    antes = Cambio.objects.count()

    for usuario in (g.compras, g.direccion, en_todas):
        client.force_login(usuario)
        assert client.post(reverse(GENERAR)).status_code == 403
        assert client.post(reverse(REVOCAR)).status_code == 403

    assert Cambio.objects.count() == antes
    assert _subir(script, token, ("A1532.xml", INGRESO)).status_code == 200
    # El administrador sí lo revoca (control).
    client.force_login(admin)
    client.post(reverse(REVOCAR))
    assert _subir(script, token, ("NC88.xml", xml("egreso"))).status_code == 401


def test_regenerar_y_revocar_dejan_sin_servir_al_anterior_y_la_pantalla_dice_cuando_se_genero_y_uso(
    client, script, admin, demo, archivos_en_memoria, time_machine
):
    rocio = crear_administrador("rocio")
    client.force_login(admin)
    time_machine.move_to(datetime(2026, 11, 8, 23, 50, tzinfo=CENTRO), tick=False)
    viejo = _generar(client)
    client.force_login(rocio)
    time_machine.move_to(datetime(2026, 11, 9, 23, 40, tzinfo=CENTRO), tick=False)

    nuevo = _generar(client)

    assert nuevo != viejo
    assert _vigente(client) == "Generado el 9 Nov 2026, 23:40 por rocio. Aún no se ha usado."
    # El anterior ya no sirve, ni cuenta como uso.
    assert _subir(script, viejo, ("A1532.xml", INGRESO)).status_code == 401
    assert _vigente(client).endswith("Aún no se ha usado.")
    # El nuevo sí (control), y la pantalla dice cuándo se usó.
    time_machine.move_to(datetime(2026, 11, 10, 0, 20, tzinfo=CENTRO), tick=False)
    assert _subir(script, nuevo, ("A1532.xml", INGRESO)).status_code == 200
    assert _vigente(client) == (
        "Generado el 9 Nov 2026, 23:40 por rocio. Usado por última vez el 10 Nov 2026, 00:20."
    )

    client.post(reverse(REVOCAR))

    assert _subir(script, nuevo, ("NC88.xml", xml("egreso"))).status_code == 401
    assert _vigente(client) == "El script no tiene token: no puede subir facturas."
    assert list(Comprobante.objects.values_list("uuid", flat=True)) == [
        "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"
    ]


def test_sin_token_con_uno_revocado_o_con_uno_equivocado_la_entrada_rechaza_sin_procesar_nada(
    client, script, admin, demo, archivos_en_memoria
):
    client.force_login(admin)
    revocado = _generar(client)
    client.post(reverse(REVOCAR))
    bueno = _generar(client)
    equivocado = bueno[:-1] + ("B" if bueno[-1] == "A" else "A")
    antes = Cambio.objects.count()

    for token in (None, "", revocado, equivocado):
        respuesta = _subir(script, token, ("A1532.xml", INGRESO))

        assert respuesta.status_code == 401, token
        assert respuesta["WWW-Authenticate"] == "Bearer"
        assert respuesta.json() == {
            "error": "Falta el token del script o ya no sirve: no se subió nada."
        }
    # El bueno, pero sin decir que es un token «Bearer».
    respuesta = script.post(
        reverse(ENTRADA), {"xml": [_xml("A1532.xml", INGRESO)]}, headers={"Authorization": bueno}
    )
    assert respuesta.status_code == 401

    assert not Comprobante.objects.exists()
    assert not archivos_en_memoria.objetos
    assert Cambio.objects.count() == antes
    assert _vigente(client).endswith("Aún no se ha usado.")
    # Con el bueno, la misma petición sí sube (control).
    assert _subir(script, bueno, ("A1532.xml", INGRESO)).status_code == 200
    assert Comprobante.objects.count() == 1


def test_con_el_token_bueno_el_script_ve_en_json_lo_mismo_por_archivo_que_la_subida_a_mano(
    client, script, admin, demo, archivos_en_memoria
):
    client.force_login(admin)
    token = _generar(client)
    client.post(reverse(SUBIR), {"xml": [_xml("A1532.xml", INGRESO)]})  # ya subida a mano
    del_otro = xml("ingreso", uuid="a7d2e4b9-1c3f-4e6a-8b5d-2f9c0e1a4b73", emisor="GOPJ800101AB3")

    respuesta = _subir(
        script,
        token,
        ("octubre.zip", en_zip(("NC88.xml", xml("egreso")), ("remision.pdf", b"%PDF-1.7"))),
        ("G77.xml", del_otro),
        ("copia de A1532.xml", INGRESO),
    )

    # Los resultados y los motivos que la pantalla da por los mismos archivos
    # (test_pantallas_de_facturas.py).
    assert respuesta.status_code == 200
    assert respuesta.json() == {
        "resultados": [
            {
                "archivo": "octubre.zip/NC88.xml",
                "que_paso": "nueva",
                "motivo": "",
                "codigo": "",
                "uuid": "0B6E3D9A-4F1C-4A7E-9D2B-8C5F1E3A7D40",
            },
            {
                "archivo": "octubre.zip/remision.pdf",
                "que_paso": "rechazada",
                "motivo": "De un ZIP solo se leen los .xml: este no se abrió.",
                "codigo": "",
                "uuid": None,
            },
            {
                # A mano sale rechazada con el mismo motivo; el script la reenvía.
                "archivo": "G77.xml",
                "que_paso": "por_reintentar",
                "motivo": "Su emisor no es un proveedor validado al que esa empresa le emitió "
                "algún pedido.",
                "codigo": "",
                "uuid": None,
            },
            {
                "archivo": "copia de A1532.xml",
                "que_paso": "repetida",
                "motivo": "",
                "codigo": "",
                "uuid": "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18",
            },
        ]
    }
    egreso = Comprobante.objects.get(uuid="0B6E3D9A-4F1C-4A7E-9D2B-8C5F1E3A7D40")
    assert archivos_en_memoria.objetos[egreso.xml] == xml("egreso")


def test_un_envio_sin_archivos_dice_si_el_token_sirve_y_las_empresas_sin_subir_ni_anotar_nada(
    client, script, admin, demo, archivos_en_memoria
):
    """Con él, «revisar la instalación» del script prueba la app y el token sin subir nada, y
    nombra la empresa de su configuración que la app no tiene, por los RFC de las suyas. Lo demás
    que contesta, los pares y los UUID, en `test_la_pregunta_del_script.py`."""
    client.force_login(admin)
    token = _generar(client)
    empresas.dar_de_alta(admin, "Obra Civil del Norte", clave="OBRA", rfc="OBR180922LM7")
    antes = Cambio.objects.count()

    con_el_bueno = script.post(reverse(ENTRADA), headers={"Authorization": f"Bearer {token}"})
    sin_token = script.post(reverse(ENTRADA))

    assert con_el_bueno.status_code == 400
    assert con_el_bueno.json() == {
        "error": "Elige al menos un XML o un ZIP.",
        "empresas": [RECEPTOR, "OBR180922LM7"],
        "pares": [[RECEPTOR, EMISOR]],
        "uuids": [],
    }
    # Sin token, ni las empresas ni lo demás.
    assert sin_token.status_code == 401
    assert sin_token.json() == {
        "error": "Falta el token del script o ya no sirve: no se subió nada."
    }
    assert not Comprobante.objects.exists()
    assert not archivos_en_memoria.objetos
    assert Cambio.objects.count() == antes
    # La misma entrada, con un archivo, sí sube (control).
    assert _subir(script, token, ("A1532.xml", INGRESO)).status_code == 200
    assert Comprobante.objects.count() == 1


def test_el_script_tiene_el_mismo_tope_de_20_comprobantes(
    client, script, admin, demo, archivos_en_memoria
):
    client.force_login(admin)
    token = _generar(client)
    antes = Cambio.objects.count()

    respuesta = _subir(script, token, ("lote.zip", en_zip(*facturas_distintas(0, 21))))

    assert respuesta.status_code == 400
    assert respuesta.json() == {
        "error": "Una subida lleva a lo más 20 comprobantes y esta trae 21: no se guardó ninguno."
    }
    assert not Comprobante.objects.exists()
    assert not archivos_en_memoria.objetos
    assert Cambio.objects.count() == antes
    # Con uno menos, son 20: se guardan y contesta qué pasó con cada uno (control).
    respuesta = _subir(script, token, ("lote.zip", en_zip(*facturas_distintas(1, 21))))
    assert respuesta.status_code == 200
    resultados = respuesta.json()["resultados"]
    assert len(resultados) == Comprobante.objects.count() == 20
    assert resultados[0]["archivo"] == "lote.zip/F1.xml"
    assert {r["que_paso"] for r in resultados} == {"nueva"}


# Si el almacenamiento falla, no es culpa de ningún XML: el envío entero contesta sin 200 y el
# script lo reintenta la noche siguiente (`tests/test_contrato_del_script.py`).

SIN_ALMACENAMIENTO = (
    "No se pudo conectar con el almacenamiento de fotos: intenta de nuevo en un momento. "
    "No se guardó ninguna factura de esta subida."
)


def test_si_el_almacenamiento_falla_a_medio_envio_contesta_503_sin_guardar_ni_contar_ninguna(
    client, script, admin, demo, archivos_en_memoria, monkeypatch
):
    client.force_login(admin)
    token = _generar(client)
    antes = Cambio.objects.count()
    guardar = archivos_en_memoria.guardar

    def guarda_la_primera_y_se_cae(clave, datos, tipo):
        guardar(clave, datos, tipo)
        archivos_en_memoria.caido = True

    monkeypatch.setattr(archivos_en_memoria, "guardar", guarda_la_primera_y_se_cae)
    envio = (("A1532.xml", INGRESO), ("NC88.xml", xml("egreso")))

    respuesta = _subir(script, token, *envio)

    assert respuesta.status_code == 503
    assert respuesta.json() == {"error": SIN_ALMACENAMIENTO}
    # Ni la que llegó al bucket antes de la falla queda guardada, ni el historial cuenta la subida.
    assert not Comprobante.objects.exists()
    assert Cambio.objects.count() == antes
    # Con el bucket de vuelta, el mismo envío las da como nuevas, no como repetidas.
    monkeypatch.undo()
    archivos_en_memoria.caido = False
    respuesta = _subir(script, token, *envio)
    assert respuesta.status_code == 200
    assert [(r["archivo"], r["que_paso"]) for r in respuesta.json()["resultados"]] == [
        ("A1532.xml", "nueva"),
        ("NC88.xml", "nueva"),
    ]
    assert Comprobante.objects.count() == 2


def test_con_el_almacenamiento_caido_lo_que_no_llega_a_guardarse_sigue_rechazado_con_200(
    client, script, admin, demo, archivos_en_memoria
):
    """Un XML que no se lee, o uno de otro tipo, se rechaza por sí mismo: el script no lo reintenta,
    caiga o no el almacenamiento."""
    client.force_login(admin)
    token = _generar(client)
    traslado = xml(
        "ingreso",
        uuid="a7d2e4b9-1c3f-4e6a-8b5d-2f9c0e1a4b73",
        cambios={'TipoDeComprobante="I"': 'TipoDeComprobante="T"'},
    )
    archivos_en_memoria.caido = True

    respuesta = _subir(
        script, token, ("roto.xml", INGRESO[: len(INGRESO) // 2]), ("T9.xml", traslado)
    )

    assert respuesta.status_code == 200
    assert [(r["archivo"], r["que_paso"], r["motivo"]) for r in respuesta.json()["resultados"]] == [
        ("roto.xml", "rechazada", "El archivo no es un XML válido."),
        (
            "T9.xml",
            "rechazada",
            "No es una factura, un egreso ni un complemento de pago: es de tipo T.",
        ),
    ]
    # Control: en el mismo envío, la factura que sí llega a guardarse lo interrumpe.
    respuesta = _subir(
        script,
        token,
        ("roto.xml", INGRESO[: len(INGRESO) // 2]),
        ("T9.xml", traslado),
        ("A1532.xml", INGRESO),
    )
    assert (respuesta.status_code, respuesta.json()) == (503, {"error": SIN_ALMACENAMIENTO})
    assert not Comprobante.objects.exists()


# El script baja lo que recibe cada empresa de su configuración: una factura cuyo receptor no es
# empresa de la app es casi siempre un alta que falta, no una factura ajena.

OBRA = "OBR180922LM7"  # una empresa del script que aún no está en la app
DE_OBRA = xml("ingreso", uuid="a7d2e4b9-1c3f-4e6a-8b5d-2f9c0e1a4b73", receptor=OBRA)
SIN_ALTA = f"El receptor no es una empresa del grupo (RFC {OBRA})."


def test_por_el_script_la_factura_de_una_empresa_sin_alta_queda_por_reintentar_sin_guardarse(
    client, script, admin, demo, archivos_en_memoria
):
    client.force_login(admin)
    token = _generar(client)

    respuesta = _subir(script, token, ("O1.xml", DE_OBRA), ("A1532.xml", INGRESO))

    assert respuesta.status_code == 200
    assert [(r["archivo"], r["que_paso"], r["motivo"]) for r in respuesta.json()["resultados"]] == [
        ("O1.xml", "por_reintentar", SIN_ALTA),
        # La de la empresa que sí existe, en el mismo envío, entra (control).
        ("A1532.xml", "nueva", ""),
    ]
    assert list(Comprobante.objects.values_list("uuid", flat=True)) == [
        "5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18"
    ]
    assert list(archivos_en_memoria.objetos.values()) == [INGRESO]
    # A mano, la misma factura sigue rechazada, con el mismo motivo: ahí una persona lo lee.
    pantalla = client.post(reverse(SUBIR), {"xml": [_xml("O1.xml", DE_OBRA)]})
    assert [_texto(r) for r in elementos(pantalla.text, "[data-resultado]")] == [
        f"O1.xml Rechazada {SIN_ALTA}"
    ]
    assert Comprobante.objects.count() == 1
    # Dada de alta la empresa, el script la reenvía y entra como nueva.
    obra_civil = empresas.dar_de_alta(admin, "Obra Civil del Norte", clave="OBRA", rfc=OBRA)
    proveedor_validado(obra_civil, EMISOR, quien=admin)
    respuesta = _subir(script, token, ("O1.xml", DE_OBRA))
    assert [(r["archivo"], r["que_paso"]) for r in respuesta.json()["resultados"]] == [
        ("O1.xml", "nueva")
    ]
    assert Comprobante.objects.count() == 2


def test_con_el_almacenamiento_caido_la_de_una_empresa_sin_alta_queda_por_reintentar_con_200(
    client, script, admin, demo, archivos_en_memoria
):
    """No llega al almacenamiento: no interrumpe el envío, como lo que se rechaza."""
    client.force_login(admin)
    token = _generar(client)
    archivos_en_memoria.caido = True

    respuesta = _subir(script, token, ("O1.xml", DE_OBRA), ("roto.xml", INGRESO[:100]))

    assert respuesta.status_code == 200
    assert [(r["archivo"], r["que_paso"]) for r in respuesta.json()["resultados"]] == [
        ("O1.xml", "por_reintentar"),
        ("roto.xml", "rechazada"),
    ]


def test_el_historial_dice_quien_maneja_el_token_y_que_el_script_sube_a_nombre_de_quien_lo_genero(
    client, script, admin, demo, archivos_en_memoria
):
    rocio = crear_administrador("rocio")
    antes = Cambio.objects.count()
    client.force_login(admin)
    _generar(client)
    client.force_login(rocio)
    token = _generar(client)

    _subir(
        script,
        token,
        ("A1532.xml", INGRESO),
        ("remision.pdf", b"%PDF-1.7"),
        ("O1.xml", DE_OBRA),
        ("O2.xml", xml("ingreso", uuid="b3e8d1a6-9c2f-4a5b-8e7d-6f0a2c9b1e47", receptor=OBRA)),
    )
    client.force_login(admin)
    client.post(reverse(SUBIR), {"xml": [_xml("NC88.xml", xml("egreso"))]})
    client.post(reverse(REVOCAR))

    assert [(c.quien, c.descripcion) for c in Cambio.objects.order_by("pk")[antes:]] == [
        (admin, "Generó el token del script de descarga."),
        (rocio, "Regeneró el token del script de descarga: el anterior ya no sirve."),
        # A nombre de quien generó el token vigente, no del primero ni de quien tiene sesión; las
        # que quedaron por reintentar, aparte de las rechazadas.
        (
            rocio,
            "El script de descarga subió 4 archivos de facturas: 1 nueva, 0 repetidas, "
            "1 rechazada y 2 por reintentar.",
        ),
        # La subida a mano no dice que fue el script, ni cuenta por reintentar (control).
        (
            admin,
            "Subió 1 archivo de facturas: 1 nueva, 0 repetidas y 0 rechazadas.",
        ),
        (admin, "Revocó el token del script de descarga: el script ya no puede subir facturas."),
    ]
    factura = Comprobante.objects.get(uuid="5F3C9A1E-7B2D-4C8E-9A41-0D6E2B7C3F18")
    assert factura.subido_por == rocio


def test_el_token_deja_de_servir_si_quien_lo_genero_ya_no_puede_subir_facturas(
    client, script, admin, demo, archivos_en_memoria
):
    rocio = crear_administrador("rocio")
    client.force_login(rocio)
    token = _generar(client)
    # Mientras ella sube facturas, el script sube a su nombre (control).
    assert _subir(script, token, ("A1532.xml", INGRESO)).status_code == 200
    client.force_login(admin)

    for sin_facultad in ({"is_active": False}, {"is_active": True, "es_administrador": False}):
        usuarios.cambiar(admin, rocio, **sin_facultad)
        antes = Cambio.objects.count()

        respuesta = _subir(script, token, ("NC88.xml", xml("egreso")))

        assert respuesta.status_code == 401, sin_facultad
        assert respuesta.json() == {
            "error": "Falta el token del script o ya no sirve: no se subió nada."
        }
        assert Comprobante.objects.count() == 1
        assert Cambio.objects.count() == antes

    # De vuelta como administradora, el mismo token sirve otra vez (control).
    usuarios.cambiar(admin, rocio, es_administrador=True)
    assert _subir(script, token, ("NC88.xml", xml("egreso"))).status_code == 200
    assert Comprobante.objects.count() == 2


def test_la_pantalla_dice_que_el_token_ya_no_sirve_si_quien_lo_genero_ya_no_sube_facturas(
    client, admin, demo
):
    rocio = crear_administrador("rocio")
    client.force_login(rocio)
    _generar(client)
    client.force_login(admin)

    def no_sirve() -> list[str]:
        html = client.get(reverse(SUBIR)).text
        return [
            _texto(a) for a in elementos(elemento(html, "#token-del-script"), "[data-no-sirve]")
        ]

    assert no_sirve() == []  # control: mientras ella sube, sirve

    for sin_facultad in ({"is_active": False}, {"is_active": True, "es_administrador": False}):
        usuarios.cambiar(admin, rocio, **sin_facultad)

        assert no_sirve() == [
            "Ya no sirve: rocio ya no puede subir facturas. Regenéralo y guarda el nuevo en la "
            "cuenta del script."
        ], sin_facultad


def test_el_token_no_abre_ninguna_otra_pantalla(client, admin, demo, archivos_en_memoria):
    client.force_login(admin)
    token = _generar(client)
    # Sin la protección de formularios: lo único que detiene al intruso es la sesión que no tiene.
    intruso = Client()
    con_token = {"Authorization": f"Bearer {token}"}
    entrar = reverse("cuentas:entrar")

    for url in (reverse("inicio"), reverse("compras:empresas"), reverse(SUBIR)):
        respuesta = intruso.get(url, headers=con_token)
        assert respuesta.status_code == 302 and respuesta["Location"].startswith(entrar), url
    for url in (reverse(SUBIR), reverse(GENERAR), reverse(REVOCAR)):
        respuesta = intruso.post(url, {"xml": [_xml("A1532.xml", INGRESO)]}, headers=con_token)
        assert respuesta.status_code == 302 and respuesta["Location"].startswith(entrar), url

    assert not Comprobante.objects.exists()
    # El mismo token, en la entrada del script, sí sube: ni se regeneró ni se revocó (control).
    assert _subir(intruso, token, ("A1532.xml", INGRESO)).status_code == 200
    assert Comprobante.objects.count() == 1


# Con la configuración de Render, en otro proceso: lo que llega por HTTP se manda a HTTPS antes de
# llegar a la entrada; lo que llega por HTTPS sí llega, y sin token se rechaza (control).
_POR_HTTP_Y_POR_HTTPS = """
from django.test import Client
from django.urls import reverse
entrada = reverse("compras:entrada_del_script")
for segura in (False, True):
    respuesta = Client().post(entrada, HTTP_HOST="obra.example.com", secure=segura)
    print(respuesta.status_code, respuesta.get("Location", ""))
"""


def test_en_produccion_la_entrada_del_script_solo_responde_por_https():
    resultado = subprocess.run(
        [sys.executable, "manage.py", "shell", "--no-imports", "-c", _POR_HTTP_Y_POR_HTTPS],
        cwd=settings.BASE_DIR,
        env={
            **os.environ,
            "RENDER": "true",
            "DEBUG": "0",
            "SECRET_KEY": secrets.token_urlsafe(50),
            "ALLOWED_HOSTS": "obra.example.com",
        },
        capture_output=True,
        text=True,
        timeout=60,
    )

    assert resultado.returncode == 0, resultado.stderr
    assert resultado.stdout.splitlines() == [
        "301 https://obra.example.com/compras/facturas/script/",
        "401 ",
    ]


# En el web caben varios hilos y 512 MB: un solo trabajo pesado a la vez (`archivos.turno`).


def test_mientras_otro_trabajo_pesado_corre_la_subida_espera_y_si_no_le_toca_no_guarda(
    client, script, admin, demo, archivos_en_memoria, monkeypatch
):
    client.force_login(admin)
    token = _generar(client)
    monkeypatch.setattr(turno, "ESPERA", 0.05)
    envio = ("A1532.xml", INGRESO)

    with turno.de_uno_en_uno():
        del_script = _subir(script, token, envio)
        navegador = {"accept": "text/html"}
        a_mano = client.post(reverse(SUBIR), {"xml": [_xml(*envio)]}, headers=navegador)

    assert del_script.status_code == 503  # el script lo reintenta en su corrida siguiente
    assert del_script.json() == {"error": turno.Ocupado.MENSAJE}
    assert a_mano.status_code == 503
    assert turno.Ocupado.MENSAJE in elemento(a_mano.text, "#aviso")
    assert not Comprobante.objects.exists()
    assert _subir(script, token, envio).json()["resultados"][0]["que_paso"] == "nueva"


def test_la_espera_al_sat_no_retiene_el_turno(
    admin, demo, archivos_en_memoria, sat_en_memoria, monkeypatch
):
    monkeypatch.setattr(turno, "ESPERA", 0.05)
    libre = []
    consultar = sat_en_memoria.consultar

    def consulta_y_pide_el_turno(expresion, tiempo_limite):
        try:
            with turno.de_uno_en_uno():
                libre.append(True)
        except turno.Ocupado:
            libre.append(False)
        return consultar(expresion, tiempo_limite)

    monkeypatch.setattr(sat_en_memoria, "consultar", consulta_y_pide_el_turno)

    facturas.subir(admin, [("A1532.xml", INGRESO)])

    assert libre == [True]


def test_a_mano_al_bucket_que_no_responde_no_se_le_vuelve_a_pedir_en_esa_subida(
    admin, demo, archivos_en_memoria, monkeypatch
):
    """Cada intento tarda ~20 s con los proveedores de la subida tomados."""
    [guardada, segunda, tercera, cuarta] = facturas_distintas(1, 5)
    facturas.subir(admin, [guardada])
    intentos = []
    guardar = archivos_en_memoria.guardar

    def anota(clave, datos, tipo):
        intentos.append(clave)
        guardar(clave, datos, tipo)

    monkeypatch.setattr(archivos_en_memoria, "guardar", anota)
    archivos_en_memoria.caido = True

    resultados = facturas.subir(admin, [segunda, guardada, tercera, cuarta])

    assert len(intentos) == 1
    assert [r.que_paso for r in resultados] == ["rechazada", "repetida", "rechazada", "rechazada"]
    motivos = {r.motivo for r in resultados if r.que_paso == "rechazada"}
    assert motivos == {
        "No se pudo conectar con el almacenamiento de fotos: intenta de nuevo en un momento."
    }
    assert Comprobante.objects.count() == 1
    # La subida siguiente sí vuelve a pedirle.
    archivos_en_memoria.caido = False
    assert [r.que_paso for r in facturas.subir(admin, [segunda, tercera])] == ["nueva", "nueva"]
    assert archivos.tamano(Comprobante.objects.latest("pk").xml) > 0


def test_de_los_xml_de_una_subida_solo_hay_uno_leido_a_la_vez(
    admin, demo, archivos_en_memoria, monkeypatch
):
    """Leído entero, un comprobante pesa decenas de veces su XML: con los 20 a la vez, una subida
    grande dejaba al proceso sin memoria para la siguiente."""
    leidos, a_la_vez = [], []
    leer, guardar = lector.leer, archivos_en_memoria.guardar

    def anota(contenido):
        leido = leer(contenido)
        leidos.append(weakref.ref(leido))
        return leido

    def cuenta(clave, datos, tipo):
        gc.collect()
        a_la_vez.append(sum(leido() is not None for leido in leidos))
        guardar(clave, datos, tipo)

    monkeypatch.setattr(lector, "leer", anota)
    monkeypatch.setattr(archivos_en_memoria, "guardar", cuenta)

    resultados = facturas.subir(admin, facturas_distintas(1, 4))

    assert [r.que_paso for r in resultados] == ["nueva"] * 3
    assert a_la_vez == [1, 1, 1]
