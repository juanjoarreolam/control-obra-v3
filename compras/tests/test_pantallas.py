"""Pantallas de requisiciones: la captura del residente y lo que ven compras y dirección."""

import re
from decimal import Decimal as D
from html import unescape
from urllib.parse import urlencode

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from almacen import unidades
from compras import requisiciones
from compras.models import EstadoDeRenglon, EstadoDeRequisicion, Requisicion
from compras.tests.utiles import arboleda, lecturas_de_la_explosion, por_motivar
from cuentas.acciones import Accion
from cuentas.models import Rol
from obras import avisos
from obras.asignaciones import asignar_rol
from obras.tests.utiles import asignar, crear_usuario, nombrar
from presupuesto.models import Insumo, Presupuesto
from presupuesto.tests.utiles import (
    arriba_de_los_lotes,
    de_otro_archivo,
    modificado_en_opus,
    muros_del_3_en_el_edificio_4,
    muros_del_edificio_1_al_2,
    publicar_sintetico,
)
from tests.capturas import botones_de_maximo, capturas, topes
from tests.elementos import elemento, elementos, etiqueta, mensajes, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _url(nombre, *args):
    return reverse(f"compras:{nombre}", args=args)


def _agregar(g, requisicion, partidas, **datos):
    """La URL del paso de captura con esas partidas (una por lote) ya elegidas."""
    consulta = "&".join(f"p={p.pk}" for p in partidas)
    for campo, valor in datos.items():
        consulta += f"&{campo}={valor}"
    return f"{_url('agregar', requisicion.pk)}?{consulta}"


def test_el_residente_arma_y_envia_una_requisicion_desde_el_celular(client, g):
    client.force_login(g.residente)

    # Desde la lista de la obra, «Nueva requisición» crea el borrador.
    lista = client.get(_url("requisiciones", g.obra.pk)).text
    assert _url("nueva", g.obra.pk) in lista
    respuesta = client.post(_url("nueva", g.obra.pk))
    requisicion = Requisicion.objects.get(pedida_por=g.residente)
    assert respuesta.url == _url("requisicion", requisicion.pk)

    # Paso 1: la partida de control (una por posición, no una por lote).
    paso = client.get(_url("agregar", requisicion.pk)).text
    assert paso.count(">Muros<") == 1
    # Paso 2: los lotes de esa partida.
    paso = client.get(_agregar(g, requisicion, [g.muros(1)]) + "&lotes=1").text
    for edificio in (1, 2, 3):
        assert f'value="{g.muros(edificio).pk}"' in paso
    # Paso 3: el insumo, con su saldo por requisitar en los lotes elegidos.
    elegidas = [g.muros(1), g.muros(2)]
    paso = client.get(_agregar(g, requisicion, elegidas)).text
    assert "Cemento gris" in paso
    assert "8 bulto" in paso  # 4 + 4
    assert "Albañil" not in paso  # la mano de obra no se requisita
    # Paso 4: la cantidad.
    cemento = g.insumo("MAT-CEM")
    respuesta = client.post(
        _agregar(g, requisicion, elegidas, insumo=cemento.pk), {f"cantidad-{cemento.pk}": "6"}
    )
    assert respuesta.status_code == 302
    assert sorted(r.cantidad for r in requisicion.renglones.all()) == [D("3"), D("3")]

    detalle = client.get(_url("requisicion", requisicion.pk)).text
    del_cemento = texto(elemento(detalle, f"[data-insumo={cemento.pk}]"))
    assert del_cemento == "Cemento gris MAT-CEM 6 bulto 2 lotes · 1 partida"

    respuesta = client.post(_url("enviar", requisicion.pk))
    assert respuesta.status_code == 302
    requisicion.refresh_from_db()
    assert requisicion.folio == "R-1"


def test_nueva_requisicion_con_un_borrador_abierto_lleva_al_borrador(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    respuesta = client.post(_url("nueva", g.obra.pk), follow=True)

    assert respuesta.redirect_chain[-1][0] == _url("requisicion", borrador.pk)
    assert "Ya tienes una requisición en borrador" in respuesta.text
    assert Requisicion.objects.count() == 1


def _motivo_oculto(html: str) -> bool:
    """¿Llega oculto el campo del motivo? Sin JavaScript, nada lo muestra después."""
    apertura = elemento(html, "[data-motivo]").split(">", 1)[0]
    return re.search(r"\shidden(?=[\s=]|$)", apertura) is not None  # el atributo, no una clase


def test_rebasar_el_saldo_en_pantalla_pide_el_motivo(client, g):
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")
    url = _agregar(g, requisicion, [g.muros(1)], insumo=cemento.pk)
    assert _motivo_oculto(client.get(url).text)  # mientras no rebasa, no lo pide

    respuesta = client.post(url, {f"cantidad-{cemento.pk}": "5"})

    assert respuesta.status_code == 200
    assert not _motivo_oculto(respuesta.text)
    # Bajo la cantidad y antes de la unidad.
    assert (
        respuesta.text.index(f'name="cantidad-{cemento.pk}"')
        < respuesta.text.index(f'name="motivo-{cemento.pk}"')
        < respuesta.text.index(f'name="unidad-{cemento.pk}"')
    )
    motivo = elemento(respuesta.text, "[data-motivo]")
    assert "Rebasa el saldo por requisitar por 1 bulto" in motivo
    assert f'name="motivo-{cemento.pk}"' in motivo
    assert not requisicion.renglones.exists()

    respuesta = client.post(url, {f"cantidad-{cemento.pk}": "5", f"motivo-{cemento.pk}": "Merma"})
    assert respuesta.status_code == 302
    assert requisicion.renglones.get().motivo_de_exceso == "Merma"


def test_la_captura_ofrece_las_unidades_de_compra_del_insumo(client, g):
    kilo = unidades.definir(g.compras, g.insumo("MAT-CEM"), "kilo", D("0.02"))
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _agregar(g, requisicion, [g.muros(1)], insumo=g.insumo("MAT-CEM").pk)

    paso = client.get(url).text
    assert "1 kilo = 0.02 bulto" in paso
    assert "200 kilo" in paso  # el saldo también en la unidad de compra

    cemento = g.insumo("MAT-CEM")
    client.post(url, {f"cantidad-{cemento.pk}": "50", f"unidad-{cemento.pk}": kilo.pk})
    renglon = requisicion.renglones.get()
    assert (renglon.cantidad, renglon.unidad, renglon.cantidad_en_opus) == (
        D("50"),
        "kilo",
        D("1"),
    )


def test_un_presupuesto_sin_partidas_listas_avisa_que_se_hable_con_control_de_obra(client, g):
    publicar_sintetico(g.obra, de_otro_archivo("Urbanización"))
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    paso = client.get(_url("agregar", requisicion.pk)).text

    assert "Urbanización aún no tiene partidas de control" in paso
    assert "habla con control de obra" in paso


def test_un_presupuesto_sin_lotes_salta_el_paso_de_los_lotes(client):
    g = arboleda(nivel_de_lotificacion=None)
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    (presupuesto,) = Presupuesto.objects.filter(obra=g.obra)

    paso = client.get(_url("agregar", requisicion.pk)).text

    assert "Entrega de Edificio 1" in paso
    assert "&amp;lotes=1" not in paso
    assert presupuesto.nivel_de_lotificacion is None


def test_el_borrador_solo_lo_ve_quien_lo_arma(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], g.insumo("MAT-CEM"), D("1"))

    client.force_login(g.compras)
    assert client.get(_url("requisicion", borrador.pk)).status_code == 404
    assert "Borrador" not in client.get(_url("requisiciones", g.obra.pk)).text


def test_si_al_enviar_algo_ya_rebasa_el_saldo_se_piden_los_motivos(client, g):
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", g.obra)
    suya = requisiciones.crear(otro, g.obra)
    requisiciones.agregar(suya, [g.muros(1)], g.insumo("MAT-CEM"), D("3"))
    mia = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(mia, [g.muros(1)], g.insumo("MAT-CEM"), D("2"))
    requisiciones.enviar(otro, suya)
    client.force_login(g.residente)

    respuesta = client.post(_url("enviar", mia.pk))
    assert respuesta.status_code == 200
    assert f'name="motivo-{renglon.pk}"' in respuesta.text

    respuesta = client.post(_url("enviar", mia.pk), {f"motivo-{renglon.pk}": "Urge"})
    assert respuesta.status_code == 302
    mia.refresh_from_db()
    assert mia.folio == "R-2"


def test_compras_ve_lo_que_rebasa_y_rechaza_un_renglon_con_motivo(client, g):
    requisicion = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(
        requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("5"), motivo="Se desperdició"
    )
    requisiciones.enviar(g.residente, requisicion)

    client.force_login(g.residente)
    assert client.post(_url("rechazar", renglon.pk), {"motivo": "No"}).status_code == 403

    for usuario in (g.compras, g.direccion):
        client.force_login(usuario)
        en_su_lote = {"insumo": renglon.insumo_id, "lote": renglon.lote_id}
        detalle = client.get(_url("requisicion", requisicion.pk), en_su_lote).text
        fila = elemento(detalle, f"#renglon-{renglon.pk}")
        assert "Rebasa el saldo por 1 bulto" in fila
        assert "Se desperdició" in fila

    client.force_login(g.compras)
    client.post(_url("rechazar", renglon.pk), {"motivo": "Hay en almacén"})
    renglon.refresh_from_db()
    assert renglon.estado == EstadoDeRenglon.RECHAZADO
    assert avisos.sin_leer(g.residente) == 1


def test_la_requisicion_nombra_con_su_nombre_a_quien_rechazo_y_a_quien_cancelo(client, g):
    nombrar(g.compras, "Mariana", "Quiñones Leal")
    nombrar(g.residente, "Ana Sofía", "Treviño Morales")
    requisicion = requisiciones.crear(g.residente, g.obra)
    for partida, clave, cantidad in (
        (g.muros(1), "MAT-CEM", "1"),
        (g.muros(1), "MAT-ARE", "0.5"),
        (g.muros(2), "MAT-CEM", "2"),
    ):
        requisiciones.agregar(requisicion, [partida], g.insumo(clave), D(cantidad))
    requisiciones.enviar(g.residente, requisicion)
    cemento, arena, sigue = requisicion.renglones.order_by("pk")
    requisiciones.rechazar_renglon(g.compras, cemento, "Hay en almacén")
    requisiciones.cancelar_renglon(g.residente, arena, "Ya no")

    client.force_login(g.compras)

    def resuelto(renglon) -> list[str]:
        """Lo que dice su renglón, en su insumo y su lote (#645)."""
        en_su_lote = {"insumo": renglon.insumo_id, "lote": renglon.lote_id}
        html = client.get(_url("requisicion", requisicion.pk), en_su_lote).text
        marcas = elementos(elemento(html, f"#renglon-{renglon.pk}"), "[data-resuelto]")
        return [texto(marca) for marca in marcas]

    (rechazo,), (cancelo,) = resuelto(cemento), resuelto(arena)
    assert rechazo.startswith("Rechazó Mariana Quiñones Leal (compras) · ")
    assert cancelo.startswith("Canceló Ana Sofía Treviño Morales (residente) · ")
    # Control: el renglón que sigue por pedir está en la pantalla y no dice quién lo resolvió.
    assert resuelto(sigue) == []


def test_quien_pidio_cancela_un_renglon_con_motivo(client, g):
    requisicion = requisiciones.crear(g.residente, g.obra)
    (renglon,) = requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("1"))
    requisiciones.enviar(g.residente, requisicion)
    client.force_login(g.residente)

    client.post(_url("cancelar_renglon", renglon.pk), {"motivo": "Ya no"})

    renglon.refresh_from_db()
    assert (renglon.estado, renglon.motivo) == (EstadoDeRenglon.CANCELADO, "Ya no")


def test_compras_da_de_alta_y_propone_otro_factor_con_historial(client, g):
    cemento = g.insumo("MAT-CEM")
    client.force_login(g.compras)

    client.post(_url("unidades", cemento.pk), {"nombre": "kilo", "factor": "0.02"})
    (kilo,) = unidades.de(cemento)
    client.post(
        _url("proponer_factor", cemento.pk, kilo.pk), {"factor": "0.025", "motivo": "De 40 kg."}
    )

    fila = elemento(client.get(_url("unidades", cemento.pk)).text, f"[data-unidad='{kilo.pk}']")
    assert "<strong>1 kilo = 0.02 bulto</strong>" in fila  # vale el actual hasta autorizarla
    historial = elemento(fila, "[data-historial]")
    assert "Propuso cambiar 1 kilo de 0.02 a 0.025 bulto: De 40 kg." in historial
    assert "Dio de alta 1 kilo = 0.02 bulto." in historial

    client.force_login(crear_usuario("sin-rol"))
    assert client.get(_url("unidades", cemento.pk)).status_code == 403


def test_quien_solo_ve_pedidos_consulta_las_unidades_de_compra_sin_cambiarlas(client, g):
    cemento = g.insumo("MAT-CEM")
    client.force_login(g.compras)
    client.post(_url("unidades", cemento.pk), {"nombre": "kilo", "factor": "0.02"})
    (kilo,) = unidades.de(cemento)
    consulta = crear_usuario("consulta")
    admin = get_user_model().objects.filter(es_administrador=True).first()
    rol = Rol.objects.create(nombre="Solo ve pedidos", permisos=[Accion.VER_PEDIDOS.value])
    asignar_rol(admin, consulta, rol, g.obra)
    client.force_login(consulta)

    # Control: las abre.
    pagina = client.get(_url("unidades", cemento.pk)).text
    assert "1 kilo = 0.02 bulto" in pagina
    assert (
        client.post(_url("unidades", cemento.pk), {"nombre": "caja", "factor": "2"}).status_code
        == 403
    )
    propuesta = {"factor": "0.025", "motivo": "De 40 kg."}
    assert client.post(_url("proponer_factor", cemento.pk, kilo.pk), propuesta).status_code == 403
    assert (
        client.post(_url("corregir_factor", cemento.pk, kilo.pk), {"factor": "0.025"}).status_code
        == 403
    )
    assert [(u.nombre, u.factor) for u in unidades.de(cemento)] == [("kilo", D("0.02"))]
    assert unidades.pendiente(kilo) is None


A_OTRO_SITIO = [
    "https://otro.sitio/",
    "//otro.sitio/",
    "/\\otro.sitio/",  # el navegador lee «\» como «/»: «//otro.sitio/»
    "/\t/otro.sitio/",  # y se salta el tabulador
    "javascript:alert(1)",
]


@pytest.mark.parametrize("siguiente", A_OTRO_SITIO)
def test_volver_a_otro_sitio_lleva_al_destino_por_omision(client, g, siguiente):
    cemento = g.insumo("MAT-CEM")
    client.force_login(g.compras)
    url = f"{_url('unidades', cemento.pk)}?{urlencode({'siguiente': siguiente})}"

    pagina = client.get(url).text
    respuesta = client.post(url, {"nombre": "kilo", "factor": "0.02"})

    assert "Volver a la captura" not in pagina
    assert "otro.sitio" not in pagina and "javascript:" not in pagina
    assert respuesta.url == _url("unidades", cemento.pk)


def test_volver_a_una_pagina_de_la_app_sigue_funcionando(client, g):
    cemento = g.insumo("MAT-CEM")
    client.force_login(g.compras)
    captura = f"{_url('requisiciones', g.obra.pk)}?p=1&cantidad=3"
    url = f"{_url('unidades', cemento.pk)}?{urlencode({'siguiente': captura})}"

    pagina = client.get(url).text
    respuesta = client.post(url, {"nombre": "kilo", "factor": "0.02"})

    assert f'<a href="{captura.replace("&", "&amp;")}">Volver a la captura</a>' in pagina
    assert respuesta.url == captura


def test_desde_el_inicio_se_llega_a_las_requisiciones_de_la_obra(client, g):
    client.force_login(g.residente)

    assert _url("requisiciones", g.obra.pk) in client.get(reverse("inicio")).text


def test_si_la_partida_se_retiro_a_media_captura_se_vuelve_a_elegir(client, g):
    from presupuesto.tests.utiles import edificio_4_en_lugar_del_3

    muros_del_3 = g.muros(3)
    publicar_sintetico(g.obra, edificio_4_en_lugar_del_3())
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    respuesta = client.get(_agregar(g, requisicion, [muros_del_3]))

    assert respuesta.status_code == 302
    assert respuesta.url == _url("agregar", requisicion.pk)


def test_enviar_un_renglon_cuya_partida_se_retiro_dice_cual_es(client, g):
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(3)], g.insumo("MAT-CEM"), D("1"))
    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»
    client.force_login(g.residente)

    respuesta = client.post(_url("enviar", requisicion.pk), follow=True)

    assert "«MAT-CEM Cemento gris · Muros · Entrega de Edificio 3»" in respuesta.text
    requisicion.refresh_from_db()
    assert requisicion.es_borrador


@pytest.mark.parametrize(
    "archivo, edificio, antes, hoy",
    [
        (muros_del_3_en_el_edificio_4, 3, "Entrega de Edificio 3", "Entrega de Edificio 4"),
        (muros_del_edificio_1_al_2, 1, "Entrega de Edificio 1", "Entrega de Edificio 2"),
    ],
    ids=["el lote de antes se retiro", "el lote de antes sigue vigente"],
)
def test_el_mensaje_al_enviar_nombra_cada_renglon_que_cambio_de_lote(
    client, g, archivo, edificio, antes, hoy
):
    muros = g.muros(edificio)
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [muros], g.insumo("MAT-CEM"), D("1"))
    requisiciones.agregar(requisicion, [g.cimentacion(2)], g.insumo("MAT-CEM"), D("1"))
    requisiciones.agregar(requisicion, [muros], g.insumo("MAT-ARE"), D("0.1"))
    publicar_sintetico(g.obra, archivo())
    client.force_login(g.residente)

    respuesta = client.post(_url("enviar", requisicion.pk), follow=True)

    # La Cimentación del Edificio 2 no cambió de lote: no sale en el aviso.
    assert mensajes(respuesta.text) == [
        "R-1 enviada a compras.",
        "Estos renglones cambiaron de lote porque una versión movió su partida: "
        f"«MAT-CEM Cemento gris · Muros», de {antes} a {hoy}; "
        f"«MAT-ARE Arena · Muros», de {antes} a {hoy}.",
    ]


def test_el_mensaje_al_enviar_no_avisa_nada_si_ningun_renglon_cambio_de_lote(client, g):
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(2)], g.insumo("MAT-CEM"), D("1"))
    publicar_sintetico(g.obra, muros_del_edificio_1_al_2())  # se mueve el del Edificio 1, no este
    client.force_login(g.residente)

    respuesta = client.post(_url("enviar", requisicion.pk), follow=True)

    assert mensajes(respuesta.text) == ["R-1 enviada a compras."]


def test_el_mensaje_al_enviar_dice_si_la_partida_quedo_fuera_de_los_lotes(client, g):
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.cimentacion(1)], g.insumo("MAT-CEM"), D("1"))
    publicar_sintetico(g.obra, arriba_de_los_lotes(23))  # Cimentación sube, sin lote
    client.force_login(g.residente)

    respuesta = client.post(_url("enviar", requisicion.pk), follow=True)

    assert mensajes(respuesta.text) == [
        "R-1 enviada a compras.",
        "Estos renglones cambiaron de lote porque una versión movió su partida: "
        "«MAT-CEM Cemento gris · Cimentación», de Entrega de Edificio 1 a ningún lote.",
    ]


def test_en_la_captura_solo_cuentan_los_lotes_de_la_misma_partida(client, g):
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")
    url = _agregar(g, requisicion, [g.muros(1), g.cimentacion(2)], insumo=cemento.pk)
    formulario = etiqueta(client.get(url).text, "[data-pasador]")
    accion = unescape(re.search(r'action="([^"]*)"', formulario).group(1))

    client.post(url.split("?")[0] + accion, {f"cantidad-{cemento.pk}": "1"})

    assert [r.partida for r in requisicion.renglones.all()] == [g.muros(1)]


# Acceso por rol vigente (#58): ser el autor de una requisición no basta.


def _quitar_roles(usuario, obra):
    from obras.asignaciones import quitar_rol
    from obras.models import Asignacion

    for asignacion in Asignacion.objects.filter(usuario=usuario, obra=obra):
        quitar_rol(usuario, asignacion)


def _enviada_y_borrador(g):
    """Una requisición enviada y un borrador del residente, ambos con un renglón de cemento."""
    enviada = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(enviada, [g.muros(1)], g.insumo("MAT-CEM"), D("1"))
    requisiciones.enviar(g.residente, enviada)
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], g.insumo("MAT-CEM"), D("1"))
    return enviada, borrador


def test_quien_perdio_sus_roles_en_la_obra_ya_no_abre_ni_edita_sus_requisiciones(client, g):
    from obras.tests.utiles import crear_obra

    enviada, borrador = _enviada_y_borrador(g)
    (renglon,) = enviada.renglones.all()
    # Un rol en otra obra no le da acceso a esta.
    asignar(g.residente, "residente", crear_obra("Otra obra"))
    _quitar_roles(g.residente, g.obra)
    client.force_login(g.residente)

    assert client.get(_url("requisicion", enviada.pk)).status_code == 403
    assert client.get(_url("requisicion", borrador.pk)).status_code == 403
    assert client.get(_url("agregar", borrador.pk)).status_code == 403
    assert client.post(_url("cancelar", enviada.pk), {"motivo": "Ya no"}).status_code == 403
    assert client.post(_url("cancelar_renglon", renglon.pk), {"motivo": "Ya no"}).status_code == 403
    assert client.post(_url("enviar", borrador.pk)).status_code == 403
    assert client.post(_url("descartar", borrador.pk)).status_code == 403
    (del_borrador,) = borrador.renglones.all()
    cemento = g.insumo("MAT-CEM")
    editar = f"{_url('requisicion', borrador.pk)}?insumo={cemento.pk}&editar=1"
    assert client.post(editar, {f"cantidad-{del_borrador.pk}": "2"}).status_code == 403
    quitar = reverse("compras:quitar_insumo", args=[borrador.pk, cemento.pk])
    assert client.post(quitar).status_code == 403
    enviada.refresh_from_db()
    borrador.refresh_from_db()
    assert not enviada.es_borrador and enviada.estado != EstadoDeRequisicion.CANCELADA
    assert borrador.es_borrador
    assert borrador.renglones.get().cantidad == D("1")


def test_con_un_rol_que_no_toca_requisiciones_el_autor_tampoco_las_abre(client, g):
    enviada, _ = _enviada_y_borrador(g)
    _quitar_roles(g.residente, g.obra)
    asignar(g.residente, "contabilidad", g.obra)
    client.force_login(g.residente)

    assert client.get(_url("requisicion", enviada.pk)).status_code == 403


def test_con_un_rol_que_solo_edita_requisiciones_el_autor_sigue_con_las_suyas(client, g):
    from cuentas.acciones import Accion
    from cuentas.models import Rol
    from obras.asignaciones import asignar_rol

    enviada, borrador = _enviada_y_borrador(g)
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", g.obra)
    ajena = requisiciones.crear(otro, g.obra)
    requisiciones.agregar(ajena, [g.muros(2)], g.insumo("MAT-CEM"), D("1"))
    requisiciones.enviar(otro, ajena)
    _quitar_roles(g.residente, g.obra)
    solo_pide = Rol.objects.create(nombre="Solo pide", permisos=[Accion.EDITAR_REQUISICIONES])
    asignar_rol(g.direccion, g.residente, solo_pide, g.obra)
    client.force_login(g.residente)

    assert client.get(_url("requisicion", enviada.pk)).status_code == 200
    assert client.get(_url("requisicion", borrador.pk)).status_code == 200
    assert client.get(_url("agregar", borrador.pk)).status_code == 200
    assert client.get(_url("requisicion", ajena.pk)).status_code == 403
    assert client.post(_url("enviar", borrador.pk)).status_code == 302
    borrador.refresh_from_db()
    assert not borrador.es_borrador


def test_la_captura_trae_el_maximo_en_cada_unidad_de_compra(client, g):
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    # Dos lotes de 4 bulto: el máx es lo por requisitar en los dos.
    paso = client.get(_agregar(g, requisicion, [g.muros(1), g.muros(2)], insumo=cemento.pk)).text

    (captura,) = capturas(paso)
    assert [(u["opcion"], u["tope"], u["cifra"], u["opus"]) for u in captura] == [
        ("", "8", "8", ""),
        (str(kilo.pk), "400", "400", "= 8 bulto de Opus"),
    ]
    assert botones_de_maximo(paso) == 1


def test_el_aviso_de_la_captura_dice_lo_por_requisitar_en_la_unidad_y_su_equivalente_en_opus(
    client, g
):
    cemento = g.insumo("MAT-CEM")
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    paso = client.get(_agregar(g, requisicion, [g.muros(1)], insumo=cemento.pk)).text

    (captura,) = capturas(paso)
    # El exceso y lo que se pide los pone la pantalla con lo tecleado (static/js/capturas.js).
    assert [u["aviso"] for u in captura] == [
        "Te pasas por {exceso} bulto: pides {pides} y quedan 4. Escribe el motivo.",
        f"Te pasas por {{exceso}} {kilo.nombre}: pides {{pides}} y quedan 200 {kilo.nombre} "
        "= 4 bulto de Opus. Escribe el motivo.",
    ]
    # Sin compras previas sin partida, el máx es lo por requisitar: rebasarlo pide motivo.
    assert [(u["tope"], u["sin-motivo"]) for u in captura] == [("4", "4"), ("200", "200")]
    assert [u["aviso-de-motivo"] for u in captura] == [u["aviso"] for u in captura]


@pytest.mark.parametrize("factor", ["8", "7", "0.3333333333", "3"])
def test_capturar_el_maximo_de_la_requisicion_no_pide_motivo(client, g, factor):
    cemento = g.insumo("MAT-CEM")
    caja = unidades.definir(g.compras, cemento, "caja", D(factor))
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    # Un poco ya requisitado en un lote, para que a los dos les falte distinto.
    requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("1.3"))
    url = _agregar(g, requisicion, [g.muros(1), g.muros(2)], insumo=cemento.pk)

    (maximos,) = topes(client.get(url).text)
    respuesta = client.post(
        url, {f"cantidad-{cemento.pk}": maximos[str(caja.pk)], f"unidad-{cemento.pk}": caja.pk}
    )

    assert respuesta.status_code == 302
    assert por_motivar(requisicion) == []


def test_sin_nada_por_requisitar_no_hay_maximo(client, g):
    cemento = g.insumo("MAT-CEM")
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], cemento, D("4"))
    client.force_login(g.residente)

    paso = client.get(_agregar(g, requisicion, [g.muros(1)], insumo=cemento.pk)).text

    assert topes(paso) == [{"": "0"}]


# Varios insumos en la misma captura.


def _marcados(html: str) -> set[str]:
    """Los insumos (pk) que el paso 3 trae marcados: casillas `insumo` con `checked`."""
    return set(re.findall(r'<input type="checkbox" name="insumo" value="(\d+)" checked', html))


def _casillas(html: str) -> set[str]:
    return set(re.findall(r'<input type="checkbox" name="insumo" value="(\d+)"', html))


def _clavo(g):
    return Insumo.objects.create(
        obra=g.obra, clave="MAT-CLA", descripcion="Clavo", unidad="kg", tipo=1, costo=40
    )


def test_el_paso_3_marca_varios_insumos_y_buscar_conserva_los_marcados(client, g):
    cemento, arena, clavo = g.insumo("MAT-CEM"), g.insumo("MAT-ARE"), _clavo(g)
    alambre = Insumo.objects.create(
        obra=g.obra, clave="MAT-ALA", descripcion="Alambre", unidad="kg", tipo=1, costo=30
    )
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _agregar(g, requisicion, [g.muros(1)])

    # Las casillas de la partida, con lo por requisitar de cada insumo.
    paso = client.get(url).text
    assert {str(cemento.pk), str(arena.pk)} <= _casillas(paso)
    assert _marcados(paso) == set()
    assert "Por requisitar: 4 bulto" in paso

    # Buscar con el cemento marcado: sigue en el paso 3, con el cemento marcado.
    paso = client.get(f"{url}&insumo={cemento.pk}&q=Clav&buscar=1").text
    assert "¿Qué insumos?" in paso
    assert _marcados(paso) == {str(cemento.pk)}
    assert str(clavo.pk) in _casillas(paso)
    assert "Continuar con 1 insumo" in paso

    # Otra búsqueda con el clavo marcado: el clavo sigue marcado aunque ya no salga al buscar.
    paso = client.get(f"{url}&insumo={cemento.pk}&insumo={clavo.pk}&q=Alam&buscar=1").text
    assert _marcados(paso) == {str(cemento.pk), str(clavo.pk)}
    assert str(alambre.pk) in _casillas(paso) - _marcados(paso)
    assert "Continuar con 2 insumos" in paso


def _varios(g, requisicion, partidas, insumos):
    """La URL del paso 4 con esos insumos marcados."""
    return _agregar(g, requisicion, partidas) + "".join(f"&insumo={i.pk}" for i in insumos)


def test_el_paso_4_agrega_cada_insumo_con_cantidad_como_su_propio_renglon(client, g):
    cemento, arena, revolvedora = (g.insumo(c) for c in ("MAT-CEM", "MAT-ARE", "EQ-REV"))
    kilo = unidades.definir(g.compras, cemento, "kilo", D("0.02"))
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _varios(g, requisicion, [g.muros(1), g.muros(2)], [cemento, arena, revolvedora])

    # Un bloque por insumo, cada uno con su tope en cada unidad, y un solo botón de agregar.
    # Sin JavaScript se ven todos, apilados: solo el script los recorre uno a uno.
    paso = client.get(url).text
    assert [list(t) for t in topes(paso)] == [["", str(kilo.pk)], [""], [""]]
    assert not re.findall(r"<section[^>]*data-bloque[^>]*\shidden", paso)
    assert paso.count("Agregar a la requisición</button>") == 1

    respuesta = client.post(
        url,
        {
            f"cantidad-{cemento.pk}": "300",
            f"unidad-{cemento.pk}": kilo.pk,
            f"cantidad-{arena.pk}": "1.2",
            f"unidad-{arena.pk}": "",
            f"cantidad-{revolvedora.pk}": "",  # sin cantidad: no se agrega
            f"unidad-{revolvedora.pk}": "",
        },
        follow=True,
    )

    assert respuesta.redirect_chain[-1][0] == _url("requisicion", requisicion.pk)
    assert "2 insumos agregados." in respuesta.text
    renglones = requisicion.renglones.select_related("insumo", "partida__lote")
    assert sorted((r.insumo.clave, r.partida.lote.nombre[-1], r.cantidad) for r in renglones) == [
        ("MAT-ARE", "1", D("0.6")),
        ("MAT-ARE", "2", D("0.6")),
        ("MAT-CEM", "1", D("150")),
        ("MAT-CEM", "2", D("150")),
    ]


def _con_error(html: str) -> list[str]:
    """Los insumos (pk) cuyos bloques del paso 4 la pantalla marca con error, en orden."""
    return re.findall(r'data-bloque data-insumo="(\d+)"[^>]*data-error', html)


def test_si_uno_rebasa_sin_motivo_no_se_agrega_ninguno_y_se_marca_sin_perder_lo_capturado(
    client, g
):
    cemento, arena, clavo = g.insumo("MAT-CEM"), g.insumo("MAT-ARE"), _clavo(g)
    requisicion = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = _varios(g, requisicion, [g.muros(1)], [cemento, arena, clavo])
    datos = {
        f"cantidad-{cemento.pk}": "3",
        f"cantidad-{arena.pk}": "1",  # rebasa por 0.2 m3
        f"cantidad-{clavo.pk}": "2",  # fuera de la explosión
        f"motivo-{clavo.pk}": "Cimbra",
    }

    respuesta = client.post(url, datos)

    assert respuesta.status_code == 200
    assert not requisicion.renglones.exists()
    assert _con_error(respuesta.text) == [str(arena.pk)]
    # El cursor cae en el motivo que falta, no en la primera cantidad.
    assert re.findall(r'<(?:input|textarea) name="([^"]+)"[^>]* autofocus', respuesta.text) == [
        f"motivo-{arena.pk}"
    ]
    assert "Arena rebasa el saldo por requisitar: escribe el motivo." in respuesta.text
    assert "Rebasa el saldo por requisitar por 0.2 m3: escribe el motivo." in respuesta.text
    for insumo in (cemento, arena, clavo):
        campo = f"cantidad-{insumo.pk}"
        assert f'name="{campo}" value="{datos[campo]}"' in respuesta.text
    assert "Cimbra</textarea>" in respuesta.text

    datos[f"motivo-{arena.pk}"] = "Llovió"
    assert client.post(url, datos).status_code == 302
    assert requisicion.renglones.count() == 3


def _con_saldos_distintos(g):
    """Un borrador con ya 1.3 bulto de cemento en Muros del Edificio 1 y 0.5 m3 de arena en Muros
    del 2. En los dos lotes quedan 6.7 de 8 bulto de cemento, 1.1 de 1.6 m3 de arena y 4 de 4 hora
    de revolvedora. Devuelve el borrador, los dos lotes y los tres insumos."""
    cemento, arena, revolvedora = (g.insumo(c) for c in ("MAT-CEM", "MAT-ARE", "EQ-REV"))
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1.3"))
    requisiciones.agregar(borrador, [g.muros(2)], arena, D("0.5"))
    return borrador, [g.muros(1), g.muros(2)], (cemento, arena, revolvedora)


def test_el_paso_4_lee_la_explosion_lo_mismo_con_1_y_con_3_insumos(client, g):
    borrador, lotes, (cemento, arena, revolvedora) = _con_saldos_distintos(g)
    client.force_login(g.residente)
    urls = (
        _varios(g, borrador, lotes, [cemento]),
        _varios(g, borrador, lotes, [cemento, arena, revolvedora]),
    )

    def lecturas(pedir) -> list[tuple[int, int]]:
        """Con 1 y con 3 insumos, cómo responde y cuántas veces lee la explosión."""
        resultado = []
        for url in urls:
            with CaptureQueriesContext(connection) as consultas:
                respuesta = pedir(url)
            resultado.append((respuesta.status_code, lecturas_de_la_explosion(consultas)))
        return resultado

    # Al pintar, una; con un POST que rebasa, también la de `agregar_varios`; con uno que entra,
    # solo esa.
    rebasa, entra = {f"cantidad-{cemento.pk}": "100"}, {f"cantidad-{cemento.pk}": "1"}
    assert lecturas(client.get) == [(200, 1), (200, 1)]
    assert lecturas(lambda url: client.post(url, rebasa)) == [(200, 2), (200, 2)]
    assert lecturas(lambda url: client.post(url, entra)) == [(302, 1), (302, 1)]


def _lo_del_bloque(html: str, insumo) -> tuple[str, str, str, str]:
    """Del bloque del insumo en el paso 4: su leyenda, su cifra, su máx y lo más sin motivo."""
    bloque = elemento(html, f"[data-insumo={insumo.pk}]")
    (unidades_del_bloque,) = capturas(bloque)
    (en_opus,) = [u for u in unidades_del_bloque if u["opcion"] == ""]
    leyenda = re.sub(r"<[^>]+>", "", elemento(bloque, "[data-muestra=leyenda]"))
    cifra = re.sub(r"<[^>]+>", "", elemento(bloque, "[data-muestra=cifra]"))
    return leyenda, cifra, en_opus["tope"], en_opus["sin-motivo"]


def test_cada_bloque_del_paso_4_trae_su_saldo_y_su_max_tambien_tras_un_post_con_error(client, g):
    borrador, lotes, (cemento, arena, revolvedora) = _con_saldos_distintos(g)
    renglones_de_antes = borrador.renglones.count()
    client.force_login(g.residente)
    url = _varios(g, borrador, lotes, [cemento, arena, revolvedora])
    esperado = {
        cemento: ("6.7 bulto de 8 de la explosión", "6.7", "6.7", "6.7"),
        arena: ("1.1 m3 de 1.6 de la explosión", "1.1", "1.1", "1.1"),
        revolvedora: ("4 hora de 4 de la explosión", "4", "4", "4"),
    }

    paso = client.get(url).text

    assert {i: _lo_del_bloque(paso, i) for i in esperado} == esperado

    # Solo la arena rebasa, por 0.1 m3: el motivo es de ella y los bloques muestran lo mismo.
    respuesta = client.post(url, {f"cantidad-{cemento.pk}": "6.7", f"cantidad-{arena.pk}": "1.2"})

    assert respuesta.status_code == 200
    assert _con_error(respuesta.text) == [str(arena.pk)]
    motivo = elemento(elemento(respuesta.text, f"[data-insumo={arena.pk}]"), "[data-motivo]")
    assert "Rebasa el saldo por requisitar por 0.1 m3: escribe el motivo." in motivo
    assert {i: _lo_del_bloque(respuesta.text, i) for i in esperado} == esperado
    assert borrador.renglones.count() == renglones_de_antes

    # Justo en sus máx, ninguno pide motivo.
    entra = client.post(url, {f"cantidad-{cemento.pk}": "6.7", f"cantidad-{arena.pk}": "1.1"})
    assert entra.status_code == 302
    assert por_motivar(borrador) == []
