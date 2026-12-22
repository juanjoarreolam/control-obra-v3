"""Quitar la validación a un proveedor desde su ficha (ADR 0033, spec #110, ticket #121): solo el
administrador lo hace, y antes confirma. La confirmación dice cuántos comprobantes saldrán de la app
(facturas, egresos y complementos de pago del RFC del proveedor, de todas las empresas) y advierte,
sin contarlo, que lo subido a mano que no esté en el equipo del script no regresará solo. Al
confirmar, el proveedor queda sin validar y sus comprobantes salen de la base y del bucket; con
alguna factura ligada a sus pedidos se rechaza. No se protege contra el doble envío (ADR 0032): el
segundo envío encuentra que ya no está validado y lo dice.

Los datos son los de `compras.tests.validacion` (`escenario` y `con_comprobantes`).
"""

import datetime
import re

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse

from compras import facturas, proveedores, token_del_script
from compras.facturas import NO_CUMPLE_LA_REGLA as REGLA
from compras.models import (
    CfdiRelacionado,
    Comprobante,
    ConceptoDelComprobante,
    DocumentoPagado,
    Proveedor,
    SituacionDeLaFactura,
)
from compras.tests.cfdis import uuid_de_la_factura
from compras.tests.validacion import (
    ACEROS,
    ALFA,
    CEMENTOS,
    con_comprobantes,
    egreso,
    escenario,
    factura,
    subir,
)
from cuentas import historial
from cuentas.models import Cambio
from obras.tests.utiles import crear_administrador, nombrar
from tests.elementos import elemento, elementos, mensajes, texto
from tests.pagos_por_factura import transferencia

pytestmark = pytest.mark.django_db

QUITAR = "Quitar la validación"
ADVERTENCIA = (
    "Los que estén en el equipo del script vuelven a resguardo; lo que se subió a mano y no esté "
    "ahí no regresará solo."
)


@pytest.fixture
def g(archivos_en_memoria):
    g = escenario()
    g.c = con_comprobantes(g)
    return g


def _ficha(client, usuario, proveedor) -> str:
    client.force_login(usuario)
    respuesta = client.get(reverse("compras:proveedor", args=[proveedor.pk]))
    assert respuesta.status_code == 200
    return respuesta.text


def _ofrece_quitar(client, usuario, proveedor) -> bool:
    """¿La ficha de `proveedor` le ofrece a `usuario` «Quitar la validación»?"""
    html = _ficha(client, usuario, proveedor)
    if "data-quitar-la-validacion" not in html:
        return False
    return texto(elemento(html, "[data-quitar-la-validacion]")) == QUITAR


def _url(proveedor) -> str:
    return reverse("compras:quitar_la_validacion", args=[proveedor.pk])


def _abrir(client, usuario, proveedor):
    client.force_login(usuario)
    return client.get(_url(proveedor))


def _confirmacion(client, usuario, proveedor) -> str:
    """Lo que dice la confirmación de quitarle la validación a `proveedor`, a `usuario`."""
    respuesta = _abrir(client, usuario, proveedor)
    assert respuesta.status_code == 200
    return texto(elemento(respuesta.text, "[data-confirmacion]"))


def _quitar(client, usuario, proveedor):
    client.force_login(usuario)
    return client.post(_url(proveedor))


def _suyos(proveedor) -> int:
    return Comprobante.objects.filter(rfc_emisor=proveedor.rfc).count()


def _validado(proveedor) -> bool:
    return Proveedor.objects.get(pk=proveedor.pk).validado


def _renglones_de_quitar() -> list[str]:
    return list(
        Cambio.objects.filter(descripcion__startswith="Quitó la validación")
        .order_by("pk")
        .values_list("descripcion", flat=True)
    )


# «Quitar la validación» es solo del administrador y pide confirmar con la cifra y la advertencia.


def test_la_administradora_ve_quitar_la_validacion_y_la_confirmacion_dice_cuantos_salen(client, g):
    assert _ofrece_quitar(client, g.ana, g.cementos)

    assert _confirmacion(client, g.ana, g.cementos) == (
        f"Saldrán de la app 4 comprobantes de «Cementos del Valle». {ADVERTENCIA}"
    )


def test_abrir_la_confirmacion_no_quita_nada_y_cancelar_vuelve_a_la_ficha(client, g):
    respuesta = _abrir(client, g.ana, g.cementos)

    assert _validado(g.cementos)
    assert _suyos(g.cementos) == 4
    cancelar = elemento(respuesta.text, "[data-cancelar]")
    (destino,) = re.findall(r'href="([^"]+)"', cancelar)
    assert destino == reverse("compras:proveedor", args=[g.cementos.pk])
    assert texto(cancelar) == "Cancelar"
    assert _ofrece_quitar(client, g.ana, g.cementos)  # la ficha, sin cambios
    assert _renglones_de_quitar() == []


def test_con_un_solo_comprobante_la_confirmacion_lo_dice_en_singular(client, g):
    Comprobante.objects.filter(pk__in=[g.c.a2.pk, g.c.e10.pk, g.c.p11.pk]).delete()

    assert _confirmacion(client, g.ana, g.cementos) == (
        f"Saldrá de la app 1 comprobante de «Cementos del Valle». {ADVERTENCIA}"
    )


def test_sin_comprobantes_la_confirmacion_dice_que_solo_pierde_la_validacion(client, g):
    assert _confirmacion(client, g.ana, g.maderas) == (
        "No hay comprobantes de «Maderas Roble» en la app: solo pierde la validación."
    )


def test_solo_cuentan_los_del_rfc_del_proveedor_de_las_dos_empresas(client, g):
    # Los 4 de Cementos del Valle son de Alfa (3) y de Beta (1); los 2 de Aceros del Norte no suman.
    assert _confirmacion(client, g.ana, g.cementos).startswith("Saldrán de la app 4 comprobantes")
    # Control: la de Aceros del Norte cuenta los suyos.
    assert _confirmacion(client, g.ana, g.aceros).startswith(
        "Saldrán de la app 2 comprobantes de «Aceros del Norte»."
    )


def test_la_confirmacion_no_trae_mas_cifra_que_la_de_los_comprobantes(client, g):
    respuesta = _abrir(client, g.ana, g.cementos)

    assert re.findall(r"\d+", texto(elemento(respuesta.text, "#contenido"))) == ["4"]


def test_compras_no_ve_quitar_la_validacion_y_la_accion_le_contesta_403(client, g):
    assert not _ofrece_quitar(client, g.luis, g.cementos)

    assert _abrir(client, g.luis, g.cementos).status_code == 403
    assert _quitar(client, g.luis, g.cementos).status_code == 403

    assert _validado(g.cementos)
    assert _suyos(g.cementos) == 4
    assert _renglones_de_quitar() == []
    # Control: Ana Ruiz sí lo ve.
    assert _ofrece_quitar(client, g.ana, g.cementos)


def test_direccion_tampoco_quita_la_validacion(client, g):
    assert _abrir(client, g.elena, g.cementos).status_code == 403
    assert _quitar(client, g.elena, g.cementos).status_code == 403

    assert _validado(g.cementos)
    assert _suyos(g.cementos) == 4


def test_a_un_proveedor_sin_validar_no_se_le_ofrece_y_quitarle_la_validacion_lo_dice(client, g):
    Proveedor.objects.filter(pk=g.aceros.pk).update(validado_en=None, validado_por=None)

    html = _ficha(client, g.ana, g.aceros)
    assert "data-quitar-la-validacion" not in html
    assert texto(elemento(html, "[data-validar]")) == "Validar"

    respuesta = _quitar(client, g.ana, g.aceros)

    assert mensajes(client.get(respuesta.url).text) == ["«Aceros del Norte» ya no está validado."]
    assert _suyos(g.aceros) == 2
    assert _renglones_de_quitar() == []
    # Control: a Cementos del Valle, validado, sí se le ofrece.
    assert _ofrece_quitar(client, g.ana, g.cementos)


# Al confirmar, el proveedor queda sin validar y salen de la base y del bucket todos sus
# comprobantes, y solo los suyos.


def _en_la_bandeja(client, usuario, g) -> dict[str, list[str]]:
    """Los folios que `usuario` ve en cada pestaña de la bandeja de cada empresa, por pestaña."""
    client.force_login(usuario)
    vistos = {}
    for empresa in (g.alfa, g.beta):
        for pestana, marca in (
            ("por_ligar", "[data-factura]"),
            ("no_son_de_pedido", "[data-factura]"),
            ("egresos_y_pagos", "[data-egreso-o-pago]"),
        ):
            html = client.get(
                reverse("compras:facturas"), {"empresa": empresa.pk, "pestana": pestana}
            ).text
            vistos[f"{empresa.clave} {pestana}"] = sorted(
                texto(elemento(renglon, "[data-folio]")) for renglon in elementos(html, marca)
            )
    return vistos


def test_al_confirmar_queda_sin_validar_y_el_mensaje_dice_cuantos_salieron(client, g):
    respuesta = _quitar(client, g.ana, g.cementos)

    assert respuesta.url == reverse("compras:proveedor", args=[g.cementos.pk])
    html = client.get(respuesta.url).text
    assert mensajes(html) == [
        "Quitaste la validación a «Cementos del Valle»: salieron de la app 4 comprobantes."
    ]
    assert texto(elemento(html, "[data-validacion]")) == (
        "Sin validar: sus comprobantes no llegan a la app."
    )
    assert not _validado(g.cementos)
    assert _validado(g.aceros)  # control: el otro sigue validado


def test_con_un_solo_comprobante_el_mensaje_lo_dice_en_singular(client, g):
    Comprobante.objects.filter(pk__in=[g.c.a2.pk, g.c.e10.pk, g.c.p11.pk]).delete()

    respuesta = _quitar(client, g.ana, g.cementos)

    assert mensajes(client.get(respuesta.url).text) == [
        "Quitaste la validación a «Cementos del Valle»: salió de la app 1 comprobante."
    ]


def test_sus_comprobantes_salen_de_la_bandeja_de_la_base_y_del_bucket_y_los_de_otro_no(
    client, g, archivos_en_memoria, django_capture_on_commit_callbacks
):
    antes = _en_la_bandeja(client, g.ana, g)
    assert antes == {
        "CA por_ligar": ["A1", "A21", "A22"],
        "CA no_son_de_pedido": ["A2"],
        "CA egresos_y_pagos": ["10"],
        "IB por_ligar": [],
        "IB no_son_de_pedido": [],
        "IB egresos_y_pagos": ["P11"],
    }
    claves = {c.pk: c.xml for c in [*g.c.de_cementos, *g.c.de_aceros]}

    with django_capture_on_commit_callbacks(execute=True):
        _quitar(client, g.ana, g.cementos)

    assert _en_la_bandeja(client, g.ana, g) == {
        "CA por_ligar": ["A21", "A22"],
        "CA no_son_de_pedido": [],
        "CA egresos_y_pagos": [],
        "IB por_ligar": [],
        "IB no_son_de_pedido": [],
        "IB egresos_y_pagos": [],
    }
    suyos = [c.pk for c in g.c.de_cementos]
    assert not Comprobante.objects.filter(pk__in=suyos).exists()
    assert not ConceptoDelComprobante.objects.filter(comprobante__in=suyos).exists()
    assert not CfdiRelacionado.objects.filter(comprobante__in=suyos).exists()
    assert not DocumentoPagado.objects.filter(comprobante__in=suyos).exists()
    assert sorted(archivos_en_memoria.objetos) == sorted(claves[c.pk] for c in g.c.de_aceros)
    # Control: los de Aceros del Norte siguen con sus conceptos.
    assert ConceptoDelComprobante.objects.filter(comprobante=g.c.a21).exists()


def test_un_egreso_de_otro_proveedor_que_relaciona_una_factura_que_salio_se_queda(
    client, g, archivos_en_memoria
):
    (e30,) = subir(g, egreso(30, ACEROS, ALFA, 1))  # de Aceros, relaciona la A1 de Cementos

    _quitar(client, g.ana, g.cementos)

    assert not Comprobante.objects.filter(pk=g.c.a1.pk).exists()
    e30.refresh_from_db()
    assert list(e30.relacionados.values_list("uuid", flat=True)) == [uuid_de_la_factura(1)]


def test_al_perder_la_validacion_reaparece_entre_los_proveedores_por_validar(client, g):
    client.force_login(g.ana)
    _quitar(client, g.ana, g.cementos)
    _quitar(client, g.ana, g.maderas)

    html = client.get(reverse("compras:facturas"), {"empresa": g.alfa.pk}).text
    filas = [
        texto(f)
        for f in elementos(elemento(html, "[data-por-validar]"), "[data-proveedor-por-validar]")
    ]
    assert filas == ["Cementos del Valle CDV190315AB1 Validar"]
    # Control: Maderas Roble, sin ningún pedido emitido, perdió la validación pero no sale.
    assert not Proveedor.objects.get(pk=g.maderas.pk).validado


def test_lo_que_salio_no_vuelve_a_entrar_sin_validacion_por_el_script_ni_a_mano(client, g):
    contenido = factura(1, CEMENTOS, ALFA)
    script = Client(enforce_csrf_checks=True)
    token = token_del_script.generar(g.ana)

    def por_el_script():
        datos = {"xml": [SimpleUploadedFile("A1.xml", contenido, content_type="text/xml")]}
        respuesta = script.post(
            reverse("compras:entrada_del_script"),
            datos,
            headers={"Authorization": f"Bearer {token}"},
        )
        return [(r["que_paso"], r["motivo"]) for r in respuesta.json()["resultados"]]

    def a_mano():
        client.force_login(g.ana)
        datos = {"xml": [SimpleUploadedFile("A1.xml", contenido, content_type="text/xml")]}
        html = client.post(reverse("compras:subir_facturas"), datos).text
        return [texto(r) for r in elementos(html, "[data-resultado]")]

    _quitar(client, g.ana, g.cementos)

    assert por_el_script() == [("por_reintentar", REGLA)]
    assert a_mano() == [f"A1.xml Rechazada {REGLA}"]
    assert not Comprobante.objects.filter(rfc_emisor=CEMENTOS).exists()
    # Control: validado de nuevo, el mismo XML se guarda.
    proveedores.validar(g.ana, g.cementos)
    assert por_el_script() == [("nueva", "")]
    assert Comprobante.objects.get(rfc_emisor=CEMENTOS).uuid == uuid_de_la_factura(1)


def test_si_el_bucket_falla_al_borrar_un_xml_las_filas_salen_igual_y_los_demas_xml_tambien(
    client, g, archivos_en_memoria, django_capture_on_commit_callbacks, caplog, monkeypatch
):
    falla = g.c.e10.xml
    borrar = archivos_en_memoria.borrar

    def borrar_salvo_uno(clave):
        if clave == falla:
            raise ConnectionError("R2 no responde")
        borrar(clave)

    monkeypatch.setattr(archivos_en_memoria, "borrar", borrar_salvo_uno)

    with django_capture_on_commit_callbacks(execute=True):
        respuesta = _quitar(client, g.ana, g.cementos)

    assert mensajes(client.get(respuesta.url).text) == [
        "Quitaste la validación a «Cementos del Valle»: salieron de la app 4 comprobantes."
    ]
    assert not Comprobante.objects.filter(rfc_emisor=CEMENTOS).exists()
    assert sorted(archivos_en_memoria.objetos) == sorted([falla, g.c.a21.xml, g.c.a22.xml])
    avisos = [r for r in caplog.records if r.levelname == "WARNING"]
    assert [r.getMessage() for r in avisos] == [f"No se pudo borrar del bucket: {falla}"]


def test_si_algo_falla_despues_de_sacarlos_nada_sale_ni_de_la_base_ni_del_bucket(
    g, archivos_en_memoria, django_capture_on_commit_callbacks, monkeypatch
):
    """Sus XML se borran del bucket solo al confirmarse la transacción: si se deshace después de
    sacar las filas (aquí, al anotar el historial), las filas y los XML se quedan."""
    claves = sorted(archivos_en_memoria.objetos)

    def falla(*_):
        raise RuntimeError("el historial no responde")

    monkeypatch.setattr(historial, "registrar", falla)

    with django_capture_on_commit_callbacks(execute=True), pytest.raises(RuntimeError):
        proveedores.quitar_la_validacion(g.ana, g.cementos)

    assert Comprobante.objects.filter(rfc_emisor=CEMENTOS).count() == 4
    assert Proveedor.objects.get(pk=g.cementos.pk).validado
    assert sorted(archivos_en_memoria.objetos) == claves
    assert len(claves) == 6  # control: los 4 de Cementos del Valle y los 2 de Aceros del Norte


@pytest.mark.parametrize(
    "quedan, dice",
    [
        (4, "salieron de la app 4 comprobantes"),
        (1, "salió de la app 1 comprobante"),
        (0, "salieron de la app 0 comprobantes"),
    ],
)
def test_el_historial_dice_cuantos_comprobantes_salieron(client, g, quedan, dice):
    sobran = [c.pk for c in g.c.de_cementos[quedan:]]
    Comprobante.objects.filter(pk__in=sobran).delete()

    _quitar(client, g.ana, g.cementos)

    assert list(
        Cambio.objects.filter(descripcion__startswith="Quitó").values_list("quien", "descripcion")
    ) == [
        (
            g.ana.pk,
            f"Quitó la validación al proveedor «Cementos del Valle» (RFC CDV190315AB1): {dice}.",
        )
    ]


# No se quita la validación a un proveedor con alguna factura ligada.

CON_UNA_LIGADA = (
    "El proveedor «Cementos del Valle» tiene 1 factura ligada a sus pedidos: no se le puede quitar "
    "la validación. Desliga antes las ligadas desde su pedido, en «Pedidos por facturar»."
)


def test_con_una_factura_ligada_se_rechaza_y_no_cambia_nada(client, g, archivos_en_memoria):
    facturas.ligar(g.luis, g.c.a1, g.c.pedido_de_alfa)
    claves = sorted(archivos_en_memoria.objetos)
    antes = Cambio.objects.count()

    respuesta = _quitar(client, g.ana, g.cementos)

    assert mensajes(client.get(respuesta.url).text) == [CON_UNA_LIGADA]
    assert _validado(g.cementos)
    assert _suyos(g.cementos) == 4
    assert sorted(archivos_en_memoria.objetos) == claves
    assert Cambio.objects.count() == antes


def test_con_dos_facturas_ligadas_el_rechazo_dice_las_dos(client, g):
    facturas.ligar(g.luis, g.c.a1, g.c.pedido_de_alfa)
    facturas.regresar(g.luis, g.c.a2)
    facturas.ligar(g.luis, g.c.a2, g.c.pedido_de_alfa)

    respuesta = _quitar(client, g.ana, g.cementos)

    assert mensajes(client.get(respuesta.url).text) == [
        CON_UNA_LIGADA.replace("1 factura ligada", "2 facturas ligadas")
    ]
    assert _validado(g.cementos)


def test_al_desligarla_ya_se_quita(client, g):
    facturas.ligar(g.luis, g.c.a1, g.c.pedido_de_alfa)
    rechazo = _quitar(client, g.ana, g.cementos)
    assert mensajes(client.get(rechazo.url).text) == [CON_UNA_LIGADA]
    assert _validado(g.cementos)

    facturas.desligar(g.luis, g.c.a1, g.c.pedido_de_alfa)
    respuesta = _quitar(client, g.ana, g.cementos)

    assert mensajes(client.get(respuesta.url).text) == [
        "Quitaste la validación a «Cementos del Valle»: salieron de la app 4 comprobantes."
    ]
    assert not _validado(g.cementos)
    assert _suyos(g.cementos) == 0


def test_un_egreso_suyo_que_relaciona_una_ligada_de_otro_proveedor_no_frena_y_sale(client, g):
    facturas.ligar(g.luis, g.c.a21, g.c.pedido_de_aceros)
    (e31,) = subir(g, egreso(31, CEMENTOS, ALFA, 21))  # de Cementos, relaciona la A21 de Aceros

    _quitar(client, g.ana, g.cementos)

    assert not _validado(g.cementos)
    assert not Comprobante.objects.filter(pk=e31.pk).exists()
    g.c.a21.refresh_from_db()
    assert (g.c.a21.situacion, g.c.a21.pedido) == (
        SituacionDeLaFactura.LIGADA,
        g.c.pedido_de_aceros,
    )


# Ni a uno con pagos que nombran una de sus facturas, aunque ya no esté ligada: el pago se quedaría
# sin la factura que nombra (spec #172).

CON_UNA_PAGADA = (
    "El proveedor «Cementos del Valle» tiene 1 factura con pagos que la nombran: no se le puede "
    "quitar la validación."
)


def _pagar(g, *renglones):
    return transferencia(g.ana, *renglones, fecha=datetime.date(2026, 12, 9))


@pytest.mark.parametrize("como", ["ligada", "desligada", "no_es_de_pedido"])
def test_con_pagos_que_nombran_una_factura_se_rechaza_y_no_cambia_nada(
    client, g, archivos_en_memoria, como
):
    facturas.ligar(g.luis, g.c.a1, g.c.pedido_de_alfa)
    _pagar(g, (g.c.a1, "700.00"))
    if como != "ligada":
        facturas.desligar(g.luis, g.c.a1, g.c.pedido_de_alfa)
    if como == "no_es_de_pedido":
        facturas.marcar(g.luis, g.c.a1)
    claves = sorted(archivos_en_memoria.objetos)
    antes = Cambio.objects.count()

    respuesta = _quitar(client, g.ana, g.cementos)

    assert respuesta.status_code == 302
    assert mensajes(client.get(respuesta.url).text) == [CON_UNA_PAGADA]
    assert _validado(g.cementos)
    assert _suyos(g.cementos) == 4
    assert sorted(archivos_en_memoria.objetos) == claves
    assert Cambio.objects.count() == antes
    # Control: a Aceros del Norte, sin pagos, sí se le quita.
    _quitar(client, g.ana, g.aceros)
    assert not _validado(g.aceros)
    assert _suyos(g.aceros) == 0


def test_con_pagos_que_nombran_dos_el_rechazo_dice_las_dos_y_no_cuenta_los_pagos(client, g):
    _pagar(g, (g.c.a1, "700.00"), (g.c.a2, "300.00"))
    _pagar(g, (g.c.a1, "50.00"))

    respuesta = _quitar(client, g.ana, g.cementos)

    assert mensajes(client.get(respuesta.url).text) == [
        CON_UNA_PAGADA.replace(
            "1 factura con pagos que la nombran", "2 facturas con pagos que las nombran"
        )
    ]
    assert _validado(g.cementos)


def test_un_pago_sin_factura_de_su_pedido_no_frena(client, g):
    _pagar(g, (g.c.pedido_de_alfa, "500.00"))

    _quitar(client, g.ana, g.cementos)

    assert not _validado(g.cementos)
    assert _suyos(g.cementos) == 0


# Un segundo envío de «Quitar la validación» encuentra que ya no está validado y lo dice.


def test_dos_administradores_con_la_confirmacion_abierta_la_quitan_una_sola_vez(client, g):
    bruno = nombrar(crear_administrador("bruno"), "Bruno", "Díaz")
    otro = Client()
    otro.force_login(bruno)
    assert _abrir(client, g.ana, g.cementos).status_code == 200
    assert otro.get(_url(g.cementos)).status_code == 200

    _quitar(client, g.ana, g.cementos)
    respuesta = otro.post(_url(g.cementos))

    assert respuesta.status_code == 302
    assert mensajes(otro.get(respuesta.url).text) == ["«Cementos del Valle» ya no está validado."]
    assert _renglones_de_quitar() == [
        "Quitó la validación al proveedor «Cementos del Valle» (RFC CDV190315AB1): salieron de la "
        "app 4 comprobantes."
    ]


def test_dos_envios_seguidos_del_mismo_formulario_la_quitan_una_sola_vez(client, g):
    primero = _quitar(client, g.ana, g.cementos)
    segundo = _quitar(client, g.ana, g.cementos)

    assert (primero.status_code, segundo.status_code) == (302, 302)
    assert mensajes(client.get(segundo.url).text) == [
        "Quitaste la validación a «Cementos del Valle»: salieron de la app 4 comprobantes.",
        "«Cementos del Valle» ya no está validado.",
    ]
    assert len(_renglones_de_quitar()) == 1
