"""El reporte de la bolsa de la obra (#425, #426): lo abre quien ve sus montos y dice su total por
presupuesto e insumo, lo comprometido, lo recibido a una fecha y por semana de la obra, lo
disponible y cada artículo con lo pedido y lo recibido; y su Excel dice lo mismo.

La obra tiene dos presupuestos, cada edificio con 52.0004 m2 de muro (40 de muros y 0.1 por cada
uno de los 120.004 m2 de firme), 156.0012 m2 en los tres, y 80 de mano de obra por m2:

- Arboleda sintético: herramienta menor al 3 %, 374.40288.
- Urbanización sintética: herramienta menor al 5 %, 624.0048, y equipo de seguridad al 2 %,
  249.60192. Son 873.60672, y 1,248.0096 la bolsa.

De la bolsa (`armada`), en la semana de la obra que empieza en lunes:

    mar 29/09  se reciben 12 pares de guantes a 10.25      123.00   semana del 28/09
    dom 04/10  23:30, se reciben 3 cascos a 45.50          136.50   semana del 28/09
               (en UTC ya es el lunes 5)
    mié 14/10  se devuelven 2 pares de guantes             -20.50   semana del 12/10
    lun 19/10  se reciben 10 lentes a 17.30                173.00   semana del 19/10
    mar 20/10  (hoy) se piden 4 botas a 200.75, sin recibir

Lo recibido a hoy son 412; lo comprometido, 10 pares, los cascos, los lentes y las botas: 1,215;
y lo disponible, del total al centavo (1,248.01), 33.01.
"""

import datetime
import re
from decimal import Decimal as D
from html import unescape

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from compras import bolsa, devoluciones, pedidos, recepciones
from compras.tests.utiles import arboleda
from cuentas.acciones import Accion
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    EN_EL_ORDEN_COMUN,
    de_los_cuatro_presupuestos,
    de_otro_archivo,
    modificado_en_opus,
    publicar_sintetico,
    respaldo_de_los_cuatro,
)
from reportes import costo, de_la_bolsa
from reportes.notas import REDONDEO_DE_LOS_SUBTOTALES
from reportes.tests import accesos
from reportes.tests import test_costo as base
from reportes.tests.test_excel import _bloque, _filas, _libro, _liga_al_excel
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

_hoy, g = base._hoy, base.g
almacenista, cemex, robledo, foto = base.almacenista, base.cemex, base.robledo, base.foto

HOY = base.HOY


def _url(obra, *, ruta="reportes:bolsa", **parametros):
    url = reverse(ruta, args=[obra.pk])
    if parametros:
        url += "?" + "&".join(f"{k}={v}" for k, v in parametros.items())
    return url


def _url_del_excel(obra, **parametros):
    return _url(obra, ruta="reportes:bolsa_excel", **parametros)


def _publicar_la_urbanizacion(obra) -> None:
    """Otro presupuesto: la herramienta menor al 5 % en lugar del 3 %, y equipo de seguridad. Lo
    que el muro gana en porcentajes (3.20) lo pierde en revolvedora, y su precio no cambia."""
    otros_del_muro = [
        c
        for c in opus_sintetico.componentes()
        if not (c["MatrizDeRecursosId"] == 701 and c["RecursoId"] in (301, 501))
    ]
    publicar_sintetico(
        obra,
        de_otro_archivo(
            recursos=[
                *opus_sintetico.recursos(),
                opus_sintetico.recurso(302, "HE-SEG", "Equipo de seguridad", "(%)mo", 3, "0"),
            ],
            componentes=[
                *otros_del_muro,
                opus_sintetico.linea(701, 301, "0.05", "4"),
                opus_sintetico.linea(701, 302, "0.02", "1.60"),
                opus_sintetico.linea(701, 501, "0.018", "1.80"),
            ],
        ),
    )


@pytest.fixture
def pedir(g, cemex, robledo):
    """El residente pide un artículo de la bolsa y compras se lo pide a Cemex, sin lo demás que
    esté por pedir."""

    def pedido(descripcion, unidad, cantidad, precio):
        articulo = bolsa.pedir(g.residente, g.obra, descripcion, unidad, D(cantidad))
        renglon = pedidos.Renglon(articulo, D(cantidad), D(precio))
        return pedidos.crear(g.compras, g.obra, cemex, robledo, [renglon])

    return pedido


@pytest.fixture
def armada(g, almacenista, foto, pedir, time_machine):
    """La obra del docstring del módulo."""
    _publicar_la_urbanizacion(g.obra)

    def recibir(pedido):
        (renglon,) = pedido.renglones.all()
        return recepciones.recibir(
            almacenista, pedido, {renglon: renglon.cantidad}, ficha_de_la_foto=foto(pedido)
        )

    base._el_dia(time_machine, datetime.date(2026, 9, 29))
    de_los_guantes = recibir(pedir("Guantes de carnaza", "par", "12", "10.25"))
    # Domingo 4 a las 23:30 en la hora de la obra (UTC-6): en UTC ya es el lunes 5.
    time_machine.move_to(datetime.datetime(2026, 10, 5, 5, 30, tzinfo=datetime.UTC), tick=False)
    recibir(pedir("Casco blanco", "pieza", "3", "45.50"))
    base._el_dia(time_machine, datetime.date(2026, 10, 14))
    (guantes,) = de_los_guantes.renglones.all()
    devoluciones.devolver(almacenista, de_los_guantes, {guantes: D("2")}, motivo="Rotos")
    base._el_dia(time_machine, datetime.date(2026, 10, 19))
    recibir(pedir("Lentes de seguridad", "pieza", "10", "17.30"))
    base._el_dia(time_machine, HOY)
    pedir("Botas de casquillo", "par", "4", "200.75")
    return g


def test_lo_abre_quien_ve_los_montos_de_la_bolsa(client, g):
    """Una sola obra para toda la matriz rol × pantalla: los 200 y los 403 son control uno del
    otro."""
    codigos = {
        "direccion": 200,
        "compras": 200,
        "control-de-obra": 403,  # abre el reporte de costo, pero no ve la bolsa
        "contabilidad": 403,
        "residente": 403,  # abre la pantalla de la bolsa, pero no sus montos
        "almacenista": 403,
    }
    quienes = {c: (accesos.con_el_rol(c, g.obra), codigo) for c, codigo in codigos.items()}

    pantallas = {"pantalla": _url(g.obra), "excel": _url_del_excel(g.obra)}
    fallas = accesos.fallas(client, quienes, pantallas)
    assert not fallas, "\n".join(fallas)


@pytest.mark.parametrize("url", [_url, _url_del_excel], ids=["pantalla", "excel"])
def test_abrirlo_pide_ver_la_bolsa_y_no_los_reportes_ni_los_costos(client, g, url):
    admin = crear_administrador("admin-de-roles")
    solo_la_bolsa = con_rol(admin, crear_usuario("solo-la-bolsa"), g.obra, Accion.VER_BOLSA)
    sin_la_bolsa = con_rol(
        admin, crear_usuario("sin-la-bolsa"), g.obra, Accion.VER_REPORTES, Accion.VER_COSTOS
    )

    client.force_login(solo_la_bolsa)
    assert client.get(url(g.obra)).status_code == 200
    client.force_login(sin_la_bolsa)
    assert client.get(url(g.obra)).status_code == 403


def test_una_fecha_futura_es_hoy_y_una_que_no_es_fecha_no_existe(client, g):
    client.force_login(g.direccion)

    html = client.get(_url(g.obra, al="2026-12-31")).text

    assert "Recibido al 20/10/2026" in elemento(html, "[data-cifras-de-la-bolsa]")
    assert client.get(_url(g.obra, al="ayer")).status_code == 404


# ADR 0004: quien no ve la bolsa no ve ningún monto, y nadie edita el reporte.


def test_sin_ver_la_bolsa_no_sale_ningun_monto(client, armada):
    montos = (D("1248.01"), D("1215.00"), D("33.01"), D("412.00"))

    client.force_login(armada.direccion)
    con_permiso = client.get(_url(armada.obra))
    assert all(muestra_monto(con_permiso, monto) for monto in montos)

    client.force_login(base._control(armada))
    sin_permiso = client.get(_url(armada.obra))
    assert sin_permiso.status_code == 403
    assert not any(muestra_monto(sin_permiso, monto) for monto in montos)


def test_no_tiene_controles_y_enviarle_algo_da_403(client, g):
    client.force_login(g.direccion)

    contenido = elemento(client.get(_url(g.obra)).text, "#contenido")

    assert 'method="get"' in contenido  # el formulario de la fecha
    assert 'method="post"' not in contenido
    assert client.post(_url(g.obra)).status_code == 403


# Las ligas: en el menú, en la pantalla de la bolsa y en el renglón del reporte de costo.


def _reportes_del_menu(client, usuario, obra) -> list[str]:
    client.force_login(usuario)
    modulos = client.get(reverse("obras:obra", args=[obra.pk])).context["nav_modulos"]
    return [ir.ruta for grupo in modulos if grupo.titulo == "Reportes" for ir in grupo.ligas]


def test_el_menu_lo_ofrece_en_reportes_a_quien_lo_abre(client, g):
    # El de ahorro de compra (spec #2) lo abren además, sin ver la bolsa, quienes ven los reportes
    # y costos: control de obra no abre este. La bolsa de indirectos (spec #36) la abre quien abre
    # el reporte de costo.
    assert _reportes_del_menu(client, g.direccion, g.obra) == [
        "reportes:obra",
        "reportes:bolsa",
        "reportes:indirectos",
        "reportes:ahorro",
    ]
    assert _reportes_del_menu(client, g.compras, g.obra) == ["reportes:bolsa", "reportes:ahorro"]
    assert _reportes_del_menu(client, base._control(g), g.obra) == [
        "reportes:obra",
        "reportes:indirectos",
        "reportes:ahorro",
    ]


@pytest.mark.parametrize("quien", ["direccion", "compras"])
def test_la_pantalla_de_la_bolsa_liga_al_reporte_a_quien_lo_abre(client, g, quien):
    client.force_login(getattr(g, quien))

    html = client.get(reverse("compras:bolsa", args=[g.obra.pk])).text

    liga = elemento(html, "[data-otra-liga]")
    assert f'href="{_url(g.obra)}"' in liga
    assert "Reporte de la bolsa" in liga
    assert client.get(_url(g.obra)).status_code == 200


def test_quien_abre_la_bolsa_sin_ver_sus_montos_no_ve_la_liga_al_reporte(client, g):
    for usuario in (g.residente, base._control(g)):
        client.force_login(usuario)

        pantalla = client.get(reverse("compras:bolsa", args=[g.obra.pk]))

        assert pantalla.status_code == 200
        assert "Lo pedido" in elemento(pantalla.text, "#contenido")
        assert _url(g.obra) not in pantalla.text
        assert client.get(_url(g.obra)).status_code == 403


def test_el_renglon_de_la_bolsa_del_reporte_de_costo_liga_al_reporte_a_su_fecha(client, armada):
    client.force_login(armada.direccion)

    html = client.get(reverse("reportes:obra", args=[armada.obra.pk]) + "?al=2026-10-14").text

    renglon = elemento(html, "[data-renglon-de-la-bolsa]")
    assert f'href="{_url(armada.obra, al="2026-10-14")}"' in renglon
    # Sigue con sus cifras: el total de la bolsa y lo recibido a esa fecha.
    assert muestra_monto(renglon, D("1248.01"))
    assert muestra_monto(renglon, D("239.00"))


def test_el_reporte_de_costo_no_liga_al_de_la_bolsa_a_quien_no_lo_abre(client, g):
    client.force_login(base._control(g))

    html = client.get(reverse("reportes:obra", args=[g.obra.pk])).text

    assert "Materiales y equipo" in elemento(html, "[data-por-tipo]")
    assert _url(g.obra) not in html
    assert client.get(_url(g.obra)).status_code == 403


def test_el_total_va_por_presupuesto_e_insumo(armada):
    reporte = de_la_bolsa.reporte(armada.obra, HOY)

    assert [
        (grupo.clave.nombre, grupo.subtotal, [(h.insumo.clave, h.importe) for h in grupo.filas])
        for grupo in reporte.por_presupuesto
    ] == [
        ("Arboleda sintético", D("374.40288"), [("HE-MEN", D("374.40288"))]),
        (
            "Urbanización sintética",
            D("873.60672"),
            [("HE-MEN", D("624.0048")), ("HE-SEG", D("249.60192"))],
        ),
    ]
    # Los subtotales por presupuesto siguen sin redondear; el total, al centavo una sola vez.
    assert reporte.bolsa.total == D("1248.01")


@pytest.mark.parametrize(
    ("al", "recibido"),
    [
        (datetime.date(2026, 10, 3), D("123.00")),
        (datetime.date(2026, 10, 4), D("259.50")),  # lo de las 23:30 es de ese día
        (datetime.date(2026, 10, 13), D("259.50")),
        (datetime.date(2026, 10, 14), D("239.00")),  # resta lo devuelto
        (HOY, D("412.00")),
    ],
)
def test_lo_recibido_a_la_fecha_coincide_con_el_renglon_del_reporte_de_costo(armada, al, recibido):
    assert de_la_bolsa.reporte(armada.obra, al).recibido == recibido
    assert costo.de_la_obra(armada.obra, al, con_bolsa=True).bolsa.real == recibido


@pytest.mark.parametrize("al", [datetime.date(2026, 10, 3), HOY])
def test_lo_comprometido_y_lo_disponible_son_los_de_hoy_a_cualquier_fecha(armada, al):
    reporte = de_la_bolsa.reporte(armada.obra, al)

    assert (reporte.bolsa.comprometido, reporte.bolsa.disponible) == (D("1215.00"), D("33.01"))


def test_la_pantalla_dice_cada_cifra_a_la_fecha_elegida(client, armada):
    client.force_login(armada.compras)

    html = client.get(_url(armada.obra, al="2026-10-14")).text

    cifras = elemento(html, "[data-cifras-de-la-bolsa]")
    assert muestra_monto(elemento(cifras, "[data-cifra=total]"), D("1248.01"))
    assert muestra_monto(elemento(cifras, "[data-cifra=comprometido]"), D("1215.00"))
    assert muestra_monto(elemento(cifras, "[data-cifra=disponible]"), D("33.01"))
    assert muestra_monto(elemento(cifras, "[data-cifra=recibido]"), D("239.00"))
    # Lo comprometido no se sabe a otra fecha, y lo disponible sale de ello.
    assert "Comprometido hoy" in cifras
    assert "Disponible hoy" in cifras
    assert "Recibido al 14/10/2026, sin IVA" in cifras


def test_la_pantalla_dice_cada_insumo_en_su_presupuesto(client, armada):
    client.force_login(armada.direccion)

    html = client.get(_url(armada.obra)).text

    del_primero = elemento(html, '[data-grupo="Arboleda sintético"]')
    assert ">Arboleda sintético · Vivienda <" in elemento(del_primero, "[data-banda]")
    assert "HE-MEN" in del_primero
    assert muestra_monto(del_primero, D("374.40"))
    assert "HE-SEG" not in del_primero
    del_segundo = elemento(html, '[data-grupo="Urbanización sintética"]')
    assert ">Urbanización sintética · Urbanización <" in elemento(del_segundo, "[data-banda]")
    assert "Subtotal de Urbanización sintética · Urbanización<" in elemento(
        del_segundo, "[data-subtotal-de-grupo]"
    )
    assert "HE-SEG" in del_segundo
    assert muestra_monto(del_segundo, D("624.00"))
    assert muestra_monto(del_segundo, D("249.60"))
    assert muestra_monto(elemento(del_segundo, "[data-subtotal-monto]"), D("873.61"))
    assert muestra_monto(elemento(html, "[data-total-de-la-bolsa]"), D("1248.01"))


def _semanas(reporte):
    return [(fila.semana.inicio, fila.recibido) for fila in reporte.semanas]


@pytest.mark.parametrize(
    ("al", "esperadas"),
    [
        (datetime.date(2026, 10, 3), [(datetime.date(2026, 9, 28), D("123.00"))]),
        # Lo de las 23:30 del domingo es de esa semana, y las que no tienen nada no se saltan.
        (
            datetime.date(2026, 10, 13),
            [
                (datetime.date(2026, 9, 28), D("259.50")),
                (datetime.date(2026, 10, 5), D("0")),
                (datetime.date(2026, 10, 12), D("0")),
            ],
        ),
        # Una semana con solo una devolución resta.
        (
            HOY,
            [
                (datetime.date(2026, 9, 28), D("259.50")),
                (datetime.date(2026, 10, 5), D("0")),
                (datetime.date(2026, 10, 12), D("-20.50")),
                (datetime.date(2026, 10, 19), D("173.00")),
            ],
        ),
    ],
)
def test_lo_recibido_va_por_semana_de_la_obra_y_suma_lo_recibido_a_la_fecha(armada, al, esperadas):
    reporte = de_la_bolsa.reporte(armada.obra, al)

    assert _semanas(reporte) == esperadas
    assert sum(fila.recibido for fila in reporte.semanas) == reporte.recibido


def test_las_semanas_empiezan_el_dia_que_eligio_la_obra(armada):
    armada.obra.inicio_de_semana = 2  # miércoles
    armada.obra.save()

    reporte = de_la_bolsa.reporte(armada.obra, HOY)

    assert _semanas(reporte) == [
        (datetime.date(2026, 9, 23), D("123.00")),
        (datetime.date(2026, 9, 30), D("136.50")),
        (datetime.date(2026, 10, 7), D("0")),
        (datetime.date(2026, 10, 14), D("152.50")),
    ]


def test_la_pantalla_dice_lo_recibido_por_semana(client, armada):
    client.force_login(armada.direccion)

    html = client.get(_url(armada.obra, al="2026-10-14")).text

    primera, sin_nada, con_la_devolucion = elementos(html, "[data-semana-de-la-bolsa]")
    assert "Del 28/09/2026 al 04/10/2026" in primera
    assert muestra_monto(primera, D("259.50"))
    assert "Del 05/10/2026 al 11/10/2026" in sin_nada
    assert muestra_monto(sin_nada, D("0.00"))
    assert "Del 12/10/2026 al 18/10/2026" in con_la_devolucion
    assert "\N{MINUS SIGN}$20.50" in con_la_devolucion
    assert muestra_monto(elemento(html, "[data-total-recibido]"), D("239.00"))


def test_sin_nada_recibido_lo_dice_en_lugar_de_las_semanas(client, g):
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text

    assert "al 20/10/2026" in elemento(html, "[data-sin-recibido]")
    assert elementos(html, "[data-semana-de-la-bolsa]") == []
    # El total de la bolsa sí sale: no pasa porque la pantalla salga vacía.
    assert muestra_monto(elemento(html, "[data-cifra=total]"), D("374.40"))


# Cada artículo (#426): lo pedido es de hoy, porque no se sabe a otra fecha, y lo recibido, a la
# elegida. De `armada`: B-1 son los guantes, B-2 el casco, B-3 los lentes y B-4 las botas.


def _articulos(reporte):
    return [(fila.articulo.folio, fila.pedido, fila.recibido) for fila in reporte.articulos]


@pytest.mark.parametrize(
    ("al", "guantes", "cascos", "lentes"),
    [
        (datetime.date(2026, 10, 3), D("123.00"), D("0"), D("0")),
        (datetime.date(2026, 10, 4), D("123.00"), D("136.50"), D("0")),  # lo de las 23:30
        (datetime.date(2026, 10, 14), D("102.50"), D("136.50"), D("0")),  # resta lo devuelto
        (HOY, D("102.50"), D("136.50"), D("173.00")),
    ],
)
def test_cada_articulo_dice_lo_pedido_hoy_y_lo_recibido_a_la_fecha(
    armada, al, guantes, cascos, lentes
):
    reporte = de_la_bolsa.reporte(armada.obra, al)

    assert _articulos(reporte) == [
        ("B-1", D("102.50"), guantes),
        ("B-2", D("136.50"), cascos),
        ("B-3", D("173.00"), lentes),
        ("B-4", D("803.00"), D("0")),
    ]
    assert sum(fila.pedido for fila in reporte.articulos) == reporte.bolsa.comprometido
    assert sum(fila.recibido for fila in reporte.articulos) == reporte.recibido


def test_un_pedido_que_junta_articulos_le_lleva_a_cada_uno_lo_suyo(
    g, almacenista, cemex, robledo, foto
):
    """Las pijas van en dos pedidos a 1.005 la pieza: cada renglón redondea a 3.02 como en su
    pedido (sin redondear serían 6.03) y solo una ha llegado, que vale 1.01 como pedida (sin
    redondear, 1.005). Lo recibido de cada artículo suma lo recibido."""
    pijas = bolsa.pedir(g.residente, g.obra, "Pijas", "pieza", D("6"))
    brocas = bolsa.pedir(g.residente, g.obra, "Brocas", "pieza", D("2"))
    primero = pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        robledo,
        [pedidos.Renglon(pijas, D("3"), D("1.005")), pedidos.Renglon(brocas, D("2"), D("88.40"))],
    )
    pedidos.crear(g.compras, g.obra, cemex, robledo, [pedidos.Renglon(pijas, D("3"), D("1.005"))])
    recepciones.recibir(
        almacenista,
        primero,
        {
            primero.renglones.get(articulo=pijas): D("1"),
            primero.renglones.get(articulo=brocas): D("2"),
        },
        ficha_de_la_foto=foto(primero),
    )

    reporte = de_la_bolsa.reporte(g.obra, HOY)

    assert _articulos(reporte) == [
        ("B-1", D("6.04"), D("1.01")),
        ("B-2", D("176.80"), D("176.80")),
    ]
    assert (reporte.bolsa.comprometido, reporte.recibido) == (D("182.84"), D("177.81"))
    assert sum(fila.recibido for fila in reporte.articulos) == reporte.recibido


def test_lo_cancelado_rechazado_o_sin_pedir_sale_en_cero_y_no_mueve_los_totales(armada, pedir):
    cancelado = bolsa.pedir(armada.residente, armada.obra, "Cinta", "rollo", D("5"))
    bolsa.cancelar(armada.residente, cancelado, "Ya no hace falta")
    rechazado = bolsa.pedir(armada.residente, armada.obra, "Arnés", "pieza", D("1"))
    bolsa.rechazar(armada.compras, rechazado, "No va contra la bolsa")
    bolsa.pedir(armada.residente, armada.obra, "Conos", "pieza", D("6"))
    se_cancelo = pedir("Extintor", "pieza", "1", "950.00")
    pedidos.cancelar(armada.compras, se_cancelo, "Se pidió a otro")

    reporte = de_la_bolsa.reporte(armada.obra, HOY)

    assert [
        (fila.articulo.folio, fila.articulo.get_estado_display(), fila.pedido, fila.recibido)
        for fila in reporte.articulos[3:]
    ] == [
        ("B-4", "Pedido", D("803.00"), D("0")),  # lo pedido sí cuenta
        ("B-5", "Cancelado", D("0"), D("0")),
        ("B-6", "Rechazado", D("0"), D("0")),
        ("B-7", "Por pedir", D("0"), D("0")),
        ("B-8", "Por pedir", D("0"), D("0")),  # su pedido se canceló
    ]
    assert (reporte.bolsa.comprometido, reporte.recibido) == (D("1215.00"), D("412.00"))


def test_lo_cancelado_tras_devolverse_completo_dice_a_una_fecha_pasada_lo_recibido_entonces(
    g, almacenista, foto, pedir, time_machine
):
    """El estado es el de hoy y lo recibido, el de la fecha elegida: el arnés se recibió el 5, se
    devolvió completo el 12 y se canceló hoy. Al 8 sale «Cancelado» con lo recibido entonces, y la
    suma de las filas cuadra con lo recibido del reporte; a hoy, en cero."""

    def recibir(pedido):
        (renglon,) = pedido.renglones.all()
        return recepciones.recibir(
            almacenista, pedido, {renglon: renglon.cantidad}, ficha_de_la_foto=foto(pedido)
        )

    base._el_dia(time_machine, datetime.date(2026, 10, 5))
    del_arnes = recibir(pedir("Arnés", "pieza", "2", "150.25"))
    recibir(pedir("Casco blanco", "pieza", "3", "45.50"))
    base._el_dia(time_machine, datetime.date(2026, 10, 12))
    (renglon,) = del_arnes.renglones.all()
    devoluciones.devolver(almacenista, del_arnes, {renglon: D("2")}, motivo="Vienen rotos")
    base._el_dia(time_machine, HOY)
    (articulo, _) = bolsa.articulos(g.obra)
    bolsa.cancelar(g.residente, articulo, "Ya no hace falta")

    def filas_y_recibido(al):
        reporte = de_la_bolsa.reporte(g.obra, al)
        filas = [
            (fila.articulo.folio, fila.articulo.get_estado_display(), fila.pedido, fila.recibido)
            for fila in reporte.articulos
        ]
        assert sum(fila.recibido for fila in reporte.articulos) == reporte.recibido
        return filas, reporte.recibido

    assert filas_y_recibido(datetime.date(2026, 10, 8)) == (
        [
            ("B-1", "Cancelado", D("0"), D("300.50")),
            ("B-2", "Pedido", D("136.50"), D("136.50")),
        ],
        D("437.00"),
    )
    assert filas_y_recibido(HOY) == (
        [
            ("B-1", "Cancelado", D("0"), D("0")),
            ("B-2", "Pedido", D("136.50"), D("136.50")),
        ],
        D("136.50"),
    )


def test_cada_obra_lleva_solo_sus_articulos(g, pedir, cemex, robledo):
    otra = arboleda(obra="Alameda", sufijo="-alameda")
    de_la_otra = bolsa.pedir(otra.residente, otra.obra, "Guantes", "par", D("2"))
    renglon = pedidos.Renglon(de_la_otra, D("2"), D("99.50"))
    pedidos.crear(otra.compras, otra.obra, cemex, robledo, [renglon])
    pedir("Casco blanco", "pieza", "3", "45.50")

    assert _articulos(de_la_bolsa.reporte(g.obra, HOY)) == [("B-1", D("136.50"), D("0"))]
    assert _articulos(de_la_bolsa.reporte(otra.obra, HOY)) == [("B-1", D("199.00"), D("0"))]


def test_la_pantalla_dice_cada_articulo_en_su_renglon(client, armada):
    otro = crear_usuario("el-del-frente-2")
    bolsa.cancelar(
        otro, bolsa.pedir(otro, armada.obra, "Cinta canela", "rollo", D("2.5")), "Ya no hace falta"
    )
    client.force_login(armada.compras)

    html = client.get(_url(armada.obra, al="2026-10-14")).text

    guantes, casco, lentes, botas, cinta = elementos(html, "[data-articulo-de-la-bolsa]")
    # Se devolvieron 2: lo pedido baja a 10 pares y ya llegaron, y esos 2 quedan otra vez por pedir.
    assert "B-1" in guantes
    assert "Guantes de carnaza" in guantes
    assert str(armada.residente) in guantes
    assert "Por pedir" in elemento(guantes, "[data-etiqueta=Estado]")
    assert "12 par" in elemento(guantes, "[data-etiqueta=Cantidad]")
    assert muestra_monto(elemento(guantes, "[data-etiqueta=Pedido]"), D("102.50"))
    assert muestra_monto(elemento(guantes, "[data-etiqueta=Recibido]"), D("102.50"))
    assert muestra_monto(elemento(casco, "[data-etiqueta=Pedido]"), D("136.50"))
    assert muestra_monto(elemento(casco, "[data-etiqueta=Recibido]"), D("136.50"))
    # Los lentes llegan el 19: al 14 ya están pedidos y no se han recibido.
    assert "Pedido" in elemento(lentes, "[data-etiqueta=Estado]")
    assert muestra_monto(elemento(lentes, "[data-etiqueta=Pedido]"), D("173.00"))
    assert muestra_monto(elemento(lentes, "[data-etiqueta=Recibido]"), D("0.00"))
    assert muestra_monto(elemento(botas, "[data-etiqueta=Pedido]"), D("803.00"))
    assert muestra_monto(elemento(botas, "[data-etiqueta=Recibido]"), D("0.00"))
    # Lo cancelado lo dice, con quien lo pidió, y en cero.
    assert "B-5" in cinta
    assert str(otro) in cinta
    assert str(armada.residente) not in cinta
    assert "Cancelado" in elemento(cinta, "[data-etiqueta=Estado]")
    assert "2.5 rollo" in elemento(cinta, "[data-etiqueta=Cantidad]")
    assert muestra_monto(elemento(cinta, "[data-etiqueta=Pedido]"), D("0.00"))
    assert muestra_monto(elemento(cinta, "[data-etiqueta=Recibido]"), D("0.00"))
    # El pie suma lo comprometido y lo recibido a esa fecha.
    pie = elemento(html, "[data-total-de-los-articulos]")
    assert muestra_monto(elemento(pie, "[data-etiqueta=Pedido]"), D("1215.00"))
    assert muestra_monto(elemento(pie, "[data-etiqueta=Recibido]"), D("239.00"))


def test_sin_articulos_lo_dice_en_lugar_de_la_tabla(client, g):
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text

    assert "Aún no se ha pedido nada" in elemento(html, "[data-sin-articulos]")
    assert elementos(html, "[data-articulo-de-la-bolsa]") == []
    assert muestra_monto(elemento(html, "[data-cifra=total]"), D("374.40"))


@pytest.mark.parametrize("url", [_url, _url_del_excel], ids=["pantalla", "excel"])
def test_los_articulos_no_consultan_por_cada_uno(client, g, url):
    client.force_login(g.direccion)
    bolsa.pedir(g.residente, g.obra, "Guantes", "par", D("2"))

    def consultas() -> int:
        with CaptureQueriesContext(connection) as hechas:
            assert client.get(url(g.obra)).status_code == 200
        return len(hechas)

    consultas()  # lo que se queda en la sesión
    con_uno = consultas()
    bolsa.pedir(g.compras, g.obra, "Casco", "pieza", D("3"))
    bolsa.pedir(g.direccion, g.obra, "Lentes", "pieza", D("4"))

    assert consultas() == con_uno


# El Excel (#426): lo mismo que la pantalla, armado desde `reportes.de_la_bolsa`.


def _con_decimales(fila) -> tuple:
    return tuple(D(str(celda)) if isinstance(celda, int | float) else celda for celda in fila)


def _tabla(filas, *encabezado: str) -> list[tuple]:
    """Las filas de esa tabla, con sus números como `Decimal` y solo sus columnas."""
    return [_con_decimales(f[: len(encabezado)]) for f in _bloque(filas, *encabezado)]


ARTICULOS = "Folio", "Artículo", "Pidió", "Estado", "Cantidad", "Unidad", "Pedido", "Recibido"


def test_el_excel_trae_todo_lo_del_reporte_a_la_fecha_elegida(client, armada):
    cinta = bolsa.pedir(armada.residente, armada.obra, "Cinta canela", "rollo", D("2.125"))
    bolsa.cancelar(armada.residente, cinta, "Ya no hace falta")
    client.force_login(armada.compras)

    respuesta = client.get(_url_del_excel(armada.obra, al="2026-10-14"))

    hoja = _libro(respuesta)
    assert hoja.title == "Bolsa"
    assert 'filename="bolsa-bosques-arboleda-2026-10-14.xlsx"' in respuesta["Content-Disposition"]
    filas = _filas(hoja)
    assert filas[0][:3] == ("Presupuesto", "Insumo", "Importe")
    assert _tabla(filas, "Presupuesto", "Insumo", "Importe") == [
        ("Arboleda sintético", "HE-MEN Herramienta menor", D("374.40")),
        ("Subtotal de Arboleda sintético", None, D("374.40")),
        ("Urbanización sintética", "HE-MEN Herramienta menor", D("624.00")),
        ("Urbanización sintética", "HE-SEG Equipo de seguridad", D("249.60")),
        ("Subtotal de Urbanización sintética", None, D("873.61")),
        ("Total", None, D("1248.01")),
    ]
    assert _tabla(filas, "Bolsa de la obra", "Importe") == [
        ("Total", D("1248.01")),
        ("Comprometido hoy", D("1215.00")),
        ("Disponible hoy", D("33.01")),
        ("Recibido al 14/10/2026, sin IVA", D("239.00")),
    ]
    semanas = _bloque(filas, "Semana del", "Al", "Recibido")
    assert [_con_decimales(fila[:3]) for fila in semanas] == [
        (datetime.datetime(2026, 9, 28), datetime.datetime(2026, 10, 4), D("259.50")),
        (datetime.datetime(2026, 10, 5), datetime.datetime(2026, 10, 11), D("0")),
        (datetime.datetime(2026, 10, 12), datetime.datetime(2026, 10, 18), D("-20.50")),
        ("Total", None, D("239.00")),
    ]
    residente = str(armada.residente)
    assert _tabla(filas, *ARTICULOS) == [
        (
            "B-1",
            "Guantes de carnaza",
            residente,
            "Por pedir",
            D("12"),
            "par",
            D("102.50"),
            D("102.50"),
        ),
        ("B-2", "Casco blanco", residente, "Pedido", D("3"), "pieza", D("136.50"), D("136.50")),
        ("B-3", "Lentes de seguridad", residente, "Pedido", D("10"), "pieza", D("173.00"), D("0")),
        ("B-4", "Botas de casquillo", residente, "Pedido", D("4"), "par", D("803.00"), D("0")),
        # La cantidad no es un importe: no se redondea a centavos.
        ("B-5", "Cinta canela", residente, "Cancelado", D("2.125"), "rollo", D("0"), D("0")),
        ("Total", None, None, None, None, None, D("1215.00"), D("239.00")),
    ]
    datos = {fila[0]: fila[1] for fila in _bloque(filas, "Reporte de la bolsa")}
    assert datos["Obra"] == "Bosques Arboleda"
    assert datos["Recibido al"] == datetime.datetime(2026, 10, 14)
    assert datos["Importes"] == "Sin IVA"


def test_en_el_excel_un_articulo_que_empieza_con_igual_sale_como_texto(client, g):
    bolsa.pedir(g.residente, g.obra, "=1+1", "pieza", D("2"))
    bolsa.pedir(g.residente, g.obra, "Guantes", "par", D("3"))
    client.force_login(g.direccion)

    hoja = _libro(client.get(_url_del_excel(g.obra)))

    articulos = {c.value: c.data_type for c in hoja["B"] if c.value in ("=1+1", "Guantes")}
    assert articulos == {"=1+1": "s", "Guantes": "s"}


def test_cada_cifra_del_excel_es_la_de_la_pantalla(client, armada, pedir):
    pedir("Pijas", "pieza", "3", "1.005")  # 3.015: el renglón del pedido lo deja en 3.02
    client.force_login(armada.direccion)

    pantalla = client.get(_url(armada.obra, al="2026-10-04")).text
    filas = _filas(_libro(client.get(_url_del_excel(armada.obra, al="2026-10-04"))))

    renglones = elementos(pantalla, "[data-articulo-de-la-bolsa]")
    articulos = _tabla(filas, *ARTICULOS)[:-1]
    assert len(articulos) == len(renglones) == 5
    for renglon, (folio, *_, pedido, recibido) in zip(renglones, articulos, strict=True):
        assert folio in renglon
        assert muestra_monto(elemento(renglon, "[data-etiqueta=Pedido]"), pedido)
        assert muestra_monto(elemento(renglon, "[data-etiqueta=Recibido]"), recibido)
    *_, total_pedido, total_recibido = _tabla(filas, *ARTICULOS)[-1]
    pie = elemento(pantalla, "[data-total-de-los-articulos]")
    assert muestra_monto(elemento(pie, "[data-etiqueta=Pedido]"), total_pedido)
    assert muestra_monto(elemento(pie, "[data-etiqueta=Recibido]"), total_recibido)

    semanas = elementos(pantalla, "[data-semana-de-la-bolsa]")
    del_excel = _tabla(filas, "Semana del", "Al", "Recibido")[:-1]
    assert len(semanas) == len(del_excel) == 1
    assert muestra_monto(semanas[0], del_excel[0][2])

    cifras = dict(_tabla(filas, "Bolsa de la obra", "Importe"))
    for marca, rotulo in (
        ("total", "Total"),
        ("comprometido", "Comprometido hoy"),
        ("disponible", "Disponible hoy"),
        ("recibido", "Recibido al 04/10/2026, sin IVA"),
    ):
        assert muestra_monto(elemento(pantalla, f"[data-cifra={marca}]"), cifras[rotulo])


def test_las_notas_del_excel_son_las_de_la_pantalla(client, armada):
    client.force_login(armada.direccion)

    pantalla = unescape(client.get(_url(armada.obra)).text)
    filas = _filas(_libro(client.get(_url_del_excel(armada.obra))))

    notas = [fila[1] for fila in _bloque(filas, "Reporte de la bolsa") if fila[0] == "Nota"]
    assert len(notas) == 2  # las semanas y los artículos
    assert [nota for nota in notas if nota not in pantalla] == []


def test_sin_nada_el_excel_lo_dice_como_la_pantalla(client):
    obra = crear_obra("Sin presupuesto")
    usuario = crear_usuario("de-direccion")
    asignar(usuario, "direccion", obra)
    client.force_login(usuario)

    pantalla = unescape(client.get(_url(obra)).text)
    filas = _filas(_libro(client.get(_url_del_excel(obra))))

    for marca, encabezado in (
        ("[data-sin-insumos]", ("Presupuesto", "Insumo", "Importe")),
        ("[data-sin-recibido]", ("Semana del", "Al", "Recibido")),
        ("[data-sin-articulos]", ARTICULOS),
    ):
        ((nota, *demas),) = _bloque(filas, *encabezado)
        assert nota in elemento(pantalla, marca)
        assert not any(demas)
    # Las cifras sí salen: no pasa porque el libro salga vacío.
    assert dict(_tabla(filas, "Bolsa de la obra", "Importe"))["Total"] == D("0")


def test_el_excel_toma_la_fecha_como_la_pantalla(client, g):
    client.force_login(g.direccion)

    filas = _filas(_libro(client.get(_url_del_excel(g.obra, al="2026-12-31"))))

    datos = {fila[0]: fila[1] for fila in _bloque(filas, "Reporte de la bolsa")}
    assert datos["Recibido al"] == datetime.datetime(2026, 10, 20)
    assert client.get(_url_del_excel(g.obra, al="ayer")).status_code == 404


def test_nadie_le_envia_nada_al_excel(client, g):
    client.force_login(g.direccion)

    assert client.get(_url_del_excel(g.obra)).status_code == 200
    assert client.post(_url_del_excel(g.obra)).status_code == 403


def test_la_pantalla_liga_su_excel_con_su_fecha(client, g):
    client.force_login(g.direccion)

    html = client.get(_url(g.obra, al="2026-10-13")).text

    assert _liga_al_excel(html, _url_del_excel(g.obra, al="2026-10-13"))


def test_los_presupuestos_van_en_el_orden_comun_en_la_pantalla_y_el_excel(client):
    """Spec #572: cada uno de los cuatro presupuestos trae su herramienta en porcentaje; la tabla
    por presupuesto e insumo y su Excel los listan con la vivienda primero y en orden natural."""
    obra = crear_obra()
    de_los_cuatro_presupuestos(obra)
    # «Accesos» publica otra versión, con otra bolsa: la suma de los cuatro no es cuatro veces
    # la de uno.
    publicar_sintetico(obra, modificado_en_opus(respaldo=respaldo_de_los_cuatro("Accesos")))
    direccion = crear_usuario("direccion")
    asignar(direccion, "direccion", obra)
    client.force_login(direccion)

    html = client.get(_url(obra)).text

    grupos = re.findall(r'data-grupo="([^"]+)"', elemento(html, "[data-por-presupuesto]"))
    assert grupos == EN_EL_ORDEN_COMUN
    # Control: el total es el de los cuatro: tres con la bolsa del sintético (374.40288) y
    # «Accesos» con la suya tras la modificación (302.40288).
    total = (3 * D("374.40288") + D("302.40288")).quantize(D("0.01"))
    assert muestra_monto(elemento(html, "[data-total-de-la-bolsa]"), total)

    filas = _tabla(_filas(_libro(client.get(_url_del_excel(obra)))), "Presupuesto", "Insumo")
    de_cada_fila = [fila[0] for fila in filas if fila[1] is not None and fila[0] != "Total"]
    assert de_cada_fila == EN_EL_ORDEN_COMUN


# La nota del redondeo (#168): los subtotales por presupuesto van sin redondear y cada uno se
# pinta al centavo; el total, al centavo una sola vez. No se redondean: se explica.
NOTA_DEL_REDONDEO = REDONDEO_DE_LOS_SUBTOTALES


def _con_dos_presupuestos(obra) -> None:
    """`obra`, que ya tiene el sintético, con el sintético de otro archivo, también de 374.40288:
    374.40 y 374.40 contra 748.81 (de 748.80576)."""
    publicar_sintetico(obra, de_otro_archivo())


def test_si_los_subtotales_no_suman_el_total_la_pantalla_lo_explica(client, g):
    _con_dos_presupuestos(g.obra)
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text

    por_presupuesto = elemento(html, "[data-por-presupuesto]")
    assert texto(elemento(por_presupuesto, "[data-nota-del-redondeo]")) == NOTA_DEL_REDONDEO
    # Ninguna cifra cambia.
    subtotales = elementos(por_presupuesto, "[data-subtotal-monto]")
    assert [texto(subtotal) for subtotal in subtotales] == ["$374.40", "$374.40"]
    assert muestra_monto(elemento(html, "[data-total-de-la-bolsa]"), D("748.81"))
    assert de_la_bolsa.reporte(g.obra, HOY).bolsa.total == D("748.81")


def test_si_los_subtotales_suman_el_total_no_sale_la_nota_del_redondeo(client, armada):
    client.force_login(armada.direccion)

    html = client.get(_url(armada.obra)).text

    # 374.40 + 873.61 = 1,248.01: aunque los insumos (624.00 + 249.60) no sumen su subtotal.
    por_presupuesto = elemento(html, "[data-por-presupuesto]")
    subtotales = elementos(por_presupuesto, "[data-subtotal-monto]")
    assert [texto(subtotal) for subtotal in subtotales] == ["$374.40", "$873.61"]
    assert muestra_monto(elemento(html, "[data-total-de-la-bolsa]"), D("1248.01"))
    assert "data-nota-del-redondeo" not in html
    assert NOTA_DEL_REDONDEO not in unescape(html)


def test_con_un_solo_presupuesto_no_sale_la_nota_del_redondeo(client, g):
    client.force_login(g.direccion)

    html = client.get(_url(g.obra)).text

    assert "data-nota-del-redondeo" not in html
    # Control: su tabla sí sale, con su subtotal.
    assert muestra_monto(elemento(html, "[data-subtotal-monto]"), D("374.40"))


def test_el_excel_trae_la_nota_del_redondeo_como_la_pantalla(client, g, armada):
    client.force_login(g.direccion)
    otra = crear_obra("Cumbres")
    publicar_sintetico(otra)
    _con_dos_presupuestos(otra)
    asignar(g.direccion, "direccion", otra)

    def notas_del_excel(obra):
        filas = _filas(_libro(client.get(_url_del_excel(obra))))
        return [fila[1] for fila in _bloque(filas, "Reporte de la bolsa") if fila[0] == "Nota"]

    assert NOTA_DEL_REDONDEO in notas_del_excel(otra)
    por_presupuesto = elemento(client.get(_url(otra)).text, "[data-por-presupuesto]")
    assert texto(elemento(por_presupuesto, "[data-nota-del-redondeo]")) == NOTA_DEL_REDONDEO
    # Control: la de la obra cuyos subtotales cuadran no la trae, y sí las demás.
    de_la_que_cuadra = notas_del_excel(armada.obra)
    assert NOTA_DEL_REDONDEO not in de_la_que_cuadra
    assert len(de_la_que_cuadra) == 2
