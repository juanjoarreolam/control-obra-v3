"""«Rechazar» y «Cancelar renglón» en cada renglón del lote elegido de la requisición enviada
(#646): compras rechaza y quien pidió cancela, con su ventana de motivo; al terminar se vuelve al
mismo insumo y al mismo lote, con el renglón ya en su estado nuevo. El renglón pedido (entero o en
parte), cancelado o rechazado no trae botón, ni lo traen las partidas sumadas de «Todos los lotes».

La requisición de los casos (R-1, del residente, recién enviada): cemento gris (MAT-CEM) 1 bulto en
«Muros» del Edificio 1 y 2 bulto en «Muros» del Edificio 2; arena (MAT-ARE) 0.5 m3 en «Muros» del
Edificio 1."""

import re
from dataclasses import dataclass
from decimal import Decimal as D
from html import unescape
from urllib.parse import parse_qs, urlsplit

import pytest
from django.urls import reverse

from compras import empresas, pedidos, proveedores, requisiciones
from compras.models import EstadoDeRenglon, RenglonDeRequisicion, Requisicion
from compras.tests.utiles import arboleda
from cuentas.acciones import Accion
from obras import avisos
from obras.asignaciones import quitar_rol
from obras.models import Asignacion
from obras.tests.utiles import con_rol, crear_administrador, crear_usuario, nombrar
from tests.elementos import elemento, elementos, mensajes, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    g = arboleda()
    nombrar(g.compras, "Mariana", "Quiñones Leal")
    nombrar(g.residente, "Ana Sofía", "Treviño Morales")
    return g


@dataclass
class R1:
    requisicion: Requisicion
    muros_1: RenglonDeRequisicion  # cemento
    muros_2: RenglonDeRequisicion  # cemento
    arena: RenglonDeRequisicion


@pytest.fixture
def r1(g) -> R1:
    cemento, arena = g.insumo("MAT-CEM"), g.insumo("MAT-ARE")
    requisicion = requisiciones.crear(g.residente, g.obra)
    (muros_1,) = requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("1"))
    (muros_2,) = requisiciones.agregar(requisicion, [g.muros(2)], cemento, D("2"))
    (de_arena,) = requisiciones.agregar(requisicion, [g.muros(1)], arena, D("0.5"))
    requisiciones.enviar(g.residente, requisicion)
    return R1(requisicion, muros_1, muros_2, de_arena)


def _pedir(g, renglon, cantidad: str):
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    robledo = empresas.dar_de_alta(
        crear_administrador(), "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1"
    )
    renglon.refresh_from_db()
    pedidos.crear(
        g.compras, g.obra, cemex, robledo, [pedidos.Renglon(renglon, D(cantidad), D("100"))]
    )


def _en_su_lote(renglon) -> dict:
    return {"insumo": renglon.insumo_id, "lote": renglon.lote_id}


def _pantalla(client, requisicion, **en_la_direccion) -> str:
    url = reverse("compras:requisicion", args=[requisicion.pk])
    respuesta = client.get(url, en_la_direccion)
    assert respuesta.status_code == 200
    return respuesta.text


def _fila(client, renglon) -> str:
    """Su renglón, en su insumo y su lote."""
    html = _pantalla(client, renglon.requisicion, **_en_su_lote(renglon))
    return elemento(html, f"#renglon-{renglon.pk}")


def _botones(fila: str) -> list[str]:
    """Los botones del renglón que abren su ventana, como se leen."""
    return [texto(b) for b in elementos(fila, "[data-accion-del-renglon]")]


def _enviar(client, accion: str, renglon, motivo: str):
    """Envía la ventana del renglón a la dirección de su formulario, como el navegador."""
    html = _pantalla(client, renglon.requisicion, **_en_su_lote(renglon))
    ventana = elemento(html, f"#{accion}-renglon-{renglon.pk}")
    (destino,) = re.findall(r'<form method="post" action="([^"]*)"', ventana)
    return client.post(unescape(destino), {"motivo": motivo})


def _a_donde(respuesta) -> tuple[str, dict]:
    assert respuesta.status_code == 302
    partes = urlsplit(respuesta["Location"])
    return partes.path, parse_qs(partes.query)


def test_compras_rechaza_un_renglon_desde_su_lote_y_vuelve_al_mismo_lugar(client, g, r1):
    client.force_login(g.compras)
    assert _botones(_fila(client, r1.muros_1)) == ["Rechazar"]

    respuesta = _enviar(client, "rechazar", r1.muros_1, "Hay en almacén")

    ruta, consulta = _a_donde(respuesta)
    assert ruta == reverse("compras:requisicion", args=[r1.requisicion.pk])
    assert consulta == {"insumo": [str(g.insumo("MAT-CEM").pk)], "lote": [str(g.muros(1).lote_id)]}
    html = client.get(respuesta["Location"]).text
    fila = elemento(html, f"#renglon-{r1.muros_1.pk}")
    assert texto(elemento(fila, "[data-estado]")) == "Rechazado"
    assert texto(elemento(fila, "[data-motivo-del-renglon]")) == "Hay en almacén"
    assert "Mariana Quiñones Leal" in texto(elemento(fila, "[data-resuelto]"))
    assert _botones(fila) == []
    assert avisos.sin_leer(g.residente) == 1


def test_el_renglon_del_otro_lote_sigue_por_pedir_y_con_su_boton(client, g, r1):
    client.force_login(g.compras)

    _enviar(client, "rechazar", r1.muros_1, "Hay en almacén")

    fila = _fila(client, r1.muros_2)
    assert texto(elemento(fila, "[data-estado]")) == "Por pedir"
    assert _botones(fila) == ["Rechazar"]
    # Control: el del Edificio 1 sí se rechazó.
    assert texto(elemento(_fila(client, r1.muros_1), "[data-estado]")) == "Rechazado"


def test_sin_motivo_no_se_rechaza_y_lo_dice(client, g, r1):
    client.force_login(g.compras)

    respuesta = _enviar(client, "rechazar", r1.muros_1, "  ")

    html = client.get(respuesta["Location"]).text
    assert mensajes(html) == ["Escribe el motivo."]
    fila = elemento(html, f"#renglon-{r1.muros_1.pk}")
    assert texto(elemento(fila, "[data-estado]")) == "Por pedir"
    assert _botones(fila) == ["Rechazar"]
    assert avisos.sin_leer(g.residente) == 0


def test_quien_pidio_cancela_un_renglon_desde_su_lote_sin_avisar_a_nadie(client, g, r1):
    client.force_login(g.residente)
    assert _botones(_fila(client, r1.arena)) == ["Cancelar renglón"]

    respuesta = _enviar(client, "cancelar", r1.arena, "Ya no")

    ruta, consulta = _a_donde(respuesta)
    assert ruta == reverse("compras:requisicion", args=[r1.requisicion.pk])
    assert consulta == {"insumo": [str(g.insumo("MAT-ARE").pk)], "lote": [str(g.muros(1).lote_id)]}
    html = client.get(respuesta["Location"]).text
    fila = elemento(html, f"#renglon-{r1.arena.pk}")
    assert texto(elemento(fila, "[data-estado]")) == "Cancelado"
    assert texto(elemento(fila, "[data-motivo-del-renglon]")) == "Ya no"
    assert _botones(fila) == []
    for usuario in (g.residente, g.compras, g.direccion):
        assert avisos.sin_leer(usuario) == 0
    # Control: el cemento del mismo lote sigue por pedir, con su botón.
    assert _botones(_fila(client, r1.muros_1)) == ["Cancelar renglón"]


def test_quien_pidio_no_rechaza_aunque_mande_el_rechazo_a_mano(client, g, r1):
    client.force_login(g.residente)
    assert _botones(_fila(client, r1.muros_1)) == ["Cancelar renglón"]

    respuesta = client.post(
        reverse("compras:rechazar", args=[r1.muros_1.pk]), {"motivo": "Hay en almacén"}
    )

    assert respuesta.status_code == 403
    r1.muros_1.refresh_from_db()
    assert r1.muros_1.estado == EstadoDeRenglon.POR_PEDIR


def test_compras_no_cancela_aunque_mande_la_cancelacion_a_mano(client, g, r1):
    client.force_login(g.compras)
    assert _botones(_fila(client, r1.muros_1)) == ["Rechazar"]

    respuesta = client.post(
        reverse("compras:cancelar_renglon", args=[r1.muros_1.pk]), {"motivo": "Ya no"}
    )

    # No crea ni cancela requisiciones en la obra: la vista lo para antes de la operación.
    assert respuesta.status_code == 403
    r1.muros_1.refresh_from_db()
    assert r1.muros_1.estado == EstadoDeRenglon.POR_PEDIR


def _solo_ve(g, usuario):
    """Deja a `usuario` en la obra con un rol que solo ve requisiciones (sin los que tenía)."""
    admin = crear_administrador("admin-de-los-roles")
    for asignacion in Asignacion.objects.filter(usuario=usuario, obra=g.obra):
        quitar_rol(admin, asignacion)
    return con_rol(admin, usuario, g.obra, Accion.VER_REQUISICIONES)


def test_quien_pidio_y_ya_no_edita_requisiciones_no_cancela_su_renglon(client, g, r1):
    """La cancelación es de quien pidió y edita requisiciones en la obra: si le quitaron eso, la
    vista lo para (403), aunque la operación sí lo dejaría (es quien pidió). Control: antes de
    quitárselo, el mismo envío sí cancela el de «Muros» del Edificio 2."""
    client.force_login(g.residente)
    _enviar(client, "cancelar", r1.muros_2, "Ya no")
    r1.muros_2.refresh_from_db()
    assert r1.muros_2.estado == EstadoDeRenglon.CANCELADO

    _solo_ve(g, g.residente)
    respuesta = client.post(
        reverse("compras:cancelar_renglon", args=[r1.muros_1.pk]), {"motivo": "Ya no"}
    )

    assert respuesta.status_code == 403
    r1.muros_1.refresh_from_db()
    assert r1.muros_1.estado == EstadoDeRenglon.POR_PEDIR


def test_quien_solo_ve_requisiciones_ve_el_renglon_con_su_estado_sin_botones(client, g, r1):
    requisiciones.rechazar_renglon(g.compras, r1.muros_1, "Hay en almacén")
    consulta = _solo_ve(g, crear_usuario("consulta"))
    client.force_login(consulta)

    rechazado, por_pedir = _fila(client, r1.muros_1), _fila(client, r1.muros_2)

    assert texto(elemento(rechazado, "[data-estado]")) == "Rechazado"
    assert texto(elemento(por_pedir, "[data-estado]")) == "Por pedir"
    assert _botones(por_pedir) == []
    html = _pantalla(client, r1.requisicion, **_en_su_lote(r1.muros_2))
    assert "rechazar-renglon-" not in html
    assert "cancelar-renglon-" not in html


def test_el_renglon_pedido_entero_y_el_rechazado_no_traen_boton(client, g):
    cemento = g.insumo("MAT-CEM")
    requisicion = requisiciones.crear(g.residente, g.obra)
    (muros_1,) = requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("1"))
    (cimentacion_1,) = requisiciones.agregar(requisicion, [g.cimentacion(1)], cemento, D("3"))
    (muros_2,) = requisiciones.agregar(requisicion, [g.muros(2)], cemento, D("2"))
    requisiciones.enviar(g.residente, requisicion)
    requisiciones.rechazar_renglon(g.compras, muros_1, "Hay en almacén")
    _pedir(g, cimentacion_1, "3")

    for usuario, boton in ((g.compras, "Rechazar"), (g.residente, "Cancelar renglón")):
        client.force_login(usuario)
        rechazado, pedido = _fila(client, muros_1), _fila(client, cimentacion_1)
        assert texto(elemento(rechazado, "[data-estado]")) == "Rechazado"
        assert texto(elemento(pedido, "[data-estado]")) == "Pedido"
        assert _botones(rechazado) == []
        assert _botones(pedido) == []
        # Control: el que sigue por pedir sí.
        assert _botones(_fila(client, muros_2)) == [boton]


def test_el_renglon_pedido_en_parte_no_trae_boton_ni_se_rechaza(client, g, r1):
    _pedir(g, r1.muros_2, "1")
    client.force_login(g.compras)
    fila = _fila(client, r1.muros_2)
    assert texto(elemento(fila, "[data-estado]")) == "Por pedir"
    assert _botones(fila) == []
    # Control: el del Edificio 1, sin nada pedido, sí.
    assert _botones(_fila(client, r1.muros_1)) == ["Rechazar"]

    lugar = _en_su_lote(r1.muros_2)
    url = reverse("compras:rechazar", args=[r1.muros_2.pk])
    url += f"?insumo={lugar['insumo']}&lote={lugar['lote']}"
    respuesta = client.post(url, {"motivo": "No"})

    html = client.get(respuesta["Location"]).text
    assert mensajes(html) == ["«Cemento gris» ya está pedido en parte."]
    fila = elemento(html, f"#renglon-{r1.muros_2.pk}")
    assert texto(elemento(fila, "[data-estado]")) == "Por pedir"
    r1.muros_2.refresh_from_db()
    assert r1.muros_2.estado == EstadoDeRenglon.POR_PEDIR


def test_el_renglon_pedido_entero_o_ya_resuelto_no_se_rechaza_y_dice_por_que(client, g, r1):
    """Mandado a mano, como el pedido en parte: el mensaje nombra el insumo por su descripción."""
    _pedir(g, r1.muros_2, "2")
    requisiciones.rechazar_renglon(g.compras, r1.muros_1, "Hay en almacén")
    requisiciones.cancelar_renglon(g.residente, r1.arena, "Ya no")
    client.force_login(g.compras)

    for renglon, mensaje in (
        (r1.muros_2, "«Cemento gris» ya está pedido."),
        (r1.muros_1, "«Cemento gris» ya está rechazado."),
        (r1.arena, "«Arena» ya está cancelado."),
    ):
        url = reverse("compras:rechazar", args=[renglon.pk])
        respuesta = client.post(url, {"motivo": "Otra vez"}, follow=True)
        assert mensajes(respuesta.text) == [mensaje]

    estados = []
    for renglon in (r1.muros_2, r1.muros_1, r1.arena):
        renglon.refresh_from_db()
        estados.append((renglon.estado, renglon.motivo))
    assert estados == [
        (EstadoDeRenglon.PEDIDO, ""),
        (EstadoDeRenglon.RECHAZADO, "Hay en almacén"),
        (EstadoDeRenglon.CANCELADO, "Ya no"),
    ]


@pytest.mark.parametrize(
    ("quien", "accion", "titulo", "rotulo", "enviar"),
    [
        ("compras", "rechazar", "Rechazar", "Motivo (lo verá quien pidió)", "Rechazar renglón"),
        ("residente", "cancelar", "Cancelar renglón", "Motivo", "Cancelar renglón"),
    ],
)
def test_la_ventana_del_renglon_dice_cual_es_y_pide_el_motivo(
    client, g, r1, quien, accion, titulo, rotulo, enviar
):
    """La ventana de hoy: su título, el insumo y su cargo, el motivo y «Volver». Los dos
    renglones del cemento solo se distinguen por su cargo: cada ventana trae el suyo."""
    client.force_login(getattr(g, quien))

    for renglon, cargo in (
        (r1.muros_1, "Muros · Entrega de Edificio 1"),
        (r1.muros_2, "Muros · Entrega de Edificio 2"),
    ):
        html = _pantalla(client, r1.requisicion, **_en_su_lote(renglon))
        ventana = elemento(html, f"#{accion}-renglon-{renglon.pk}")
        assert texto(elemento(ventana, f"#{accion}-renglon-{renglon.pk}-titulo")) == titulo
        cual = elemento(ventana, f"#{accion}-renglon-{renglon.pk}-cual")
        assert texto(cual) == f"Cemento gris · {cargo}"
        assert re.findall(r"<label[^>]*>([^<]*)</label>", ventana) == [rotulo]
        botones = re.findall(r"<button\b.*?</button>", ventana, flags=re.S)
        assert [texto(boton) for boton in botones] == [enviar, "Volver"]


def test_direccion_lee_el_renglon_sin_rechazar_ni_cancelar(client, g, r1):
    """Dirección la ve, pero ni rechaza renglones (su rol de serie no trae
    `requisiciones.rechazar`) ni la pidió: ni el botón del renglón ni los del insumo. Control:
    compras, en la misma fila, sí trae «Rechazar»."""
    client.force_login(g.direccion)

    html = _pantalla(client, r1.requisicion, **_en_su_lote(r1.muros_1))

    fila = elemento(html, f"#renglon-{r1.muros_1.pk}")
    assert texto(elemento(fila, "[data-estado]")) == "Por pedir"
    assert _botones(fila) == []
    for marca in ("rechazar-renglon-", "cancelar-renglon-", "data-rechazar-insumo"):
        assert marca not in html
    assert "data-cancelar-insumo" not in html
    client.force_login(g.compras)
    assert _botones(_fila(client, r1.muros_1)) == ["Rechazar"]


def test_con_todos_los_lotes_no_sale_ningun_boton_por_renglon(client, g, r1):
    for usuario in (g.compras, g.residente):
        client.force_login(usuario)
        html = _pantalla(client, r1.requisicion, insumo=g.insumo("MAT-CEM").pk)

        partidas = elemento(html, "[data-partidas]")
        assert elementos(partidas, "[data-accion-del-renglon]") == []
        assert "-renglon-" not in partidas
        # Control: las partidas sumadas sí están.
        assert len(elementos(partidas, "[data-partida]")) == 1
        # Control: con un lote elegido, sí.
        assert _botones(_fila(client, r1.muros_1)) != []
