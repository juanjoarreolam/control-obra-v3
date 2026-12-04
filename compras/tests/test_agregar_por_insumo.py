"""«Agregar por insumo», paso 1 (#639): la requisición sin enviar ofrece «Agregar por partida» y
«Agregar por insumo»; el segundo abre «¿Qué insumos?», donde se marcan varios insumos de la obra.

En la obra sintética, la explosión de toda la obra pide 7.80006 hora de revolvedora (EQ-REV),
3.120024 m3 de arena (MAT-ARE) y 195.60612 bulto de cemento gris (MAT-CEM); la pantalla escribe
las cantidades a 4 decimales."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from compras import propuestas, requisiciones
from compras.propuestas import Propuesto
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_usuario
from presupuesto.models import Insumo
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    return arboleda()


def _requisicion(client, requisicion, **en_la_direccion):
    return client.get(reverse("compras:requisicion", args=[requisicion.pk]), en_la_direccion)


def _paso(client, requisicion, en_la_direccion=None):
    url = reverse("compras:agregar_por_insumo", args=[requisicion.pk])
    return client.get(url, en_la_direccion or {})


def _propuesta(g, time_machine):
    # Hoy es el martes 20/10/2026: la semana del 26/10 es la siguiente.
    time_machine.move_to(datetime.datetime(2026, 10, 20, 15, tzinfo=datetime.UTC), tick=False)
    return propuestas.crear(
        g.obra,
        datetime.date(2026, 10, 26),
        [Propuesto(g.insumo("MAT-CEM"), g.muros(1), D("4"))],
        necesidades={},
    )


def _botones(html: str) -> tuple[str, str]:
    cabecera = elemento(html, "[data-cabecera-acciones]")
    return (
        texto(elemento(cabecera, "[data-agregar-por-partida]")),
        texto(elemento(cabecera, "[data-agregar-por-insumo]")),
    )


# Los dos botones.


def test_el_borrador_ofrece_agregar_por_partida_y_por_insumo(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _requisicion(client, borrador).text

    assert _botones(html) == ("Agregar por partida", "Agregar por insumo")
    cabecera = elemento(html, "[data-cabecera-acciones]")
    assert reverse("compras:agregar", args=[borrador.pk]) in elemento(
        cabecera, "[data-agregar-por-partida]"
    )
    assert reverse("compras:agregar_por_insumo", args=[borrador.pk]) in elemento(
        cabecera, "[data-agregar-por-insumo]"
    )


def _clases(html: str, marca: str) -> set[str]:
    cabecera = elemento(html, "[data-cabecera-acciones]")
    return set(re.search(r'class="([^"]*)"', elemento(cabecera, f"[{marca}]"))[1].split())


def test_vacia_el_principal_es_agregar_por_insumo_y_con_renglones_ninguno(client, g):
    """Como el botón de antes: principal en la requisición vacía, secundario con renglones. «Agregar
    por partida» es siempre secundario: no hay dos principales."""
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    vacia = _requisicion(client, borrador).text
    requisiciones.agregar(borrador, [g.muros(1)], g.insumo("MAT-CEM"), D("1"))
    con_renglones = _requisicion(client, borrador).text

    assert _clases(vacia, "data-agregar-por-insumo") == {"boton"}
    assert _clases(vacia, "data-agregar-por-partida") == {"boton", "boton--secundario"}
    for marca in ("data-agregar-por-insumo", "data-agregar-por-partida"):
        assert _clases(con_renglones, marca) == {"boton", "boton--secundario"}


def test_la_propuesta_ofrece_los_dos_botones(client, g, time_machine):
    propuesta = _propuesta(g, time_machine)
    client.force_login(g.residente)

    html = _requisicion(client, propuesta).text

    assert _botones(html) == ("Agregar por partida", "Agregar por insumo")


def test_agregar_por_partida_abre_para_que_partida(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    respuesta = client.get(reverse("compras:agregar", args=[borrador.pk]))

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "[data-titulo-del-paso]")) == "¿Para qué partida?"


def test_cada_paso_de_agregar_por_partida_lleva_su_nombre_en_el_titulo(client, g):
    """El botón se llama «Agregar por partida» y sus cuatro pasos, en la pestaña, también."""
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    url = reverse("compras:agregar", args=[borrador.pk])
    muros, cemento = g.muros(1).pk, g.insumo("MAT-CEM").pk

    for numero, en_la_direccion in enumerate(
        ({}, {"p": muros, "lotes": "1"}, {"p": muros}, {"p": muros, "insumo": cemento}), start=1
    ):
        html = client.get(url, en_la_direccion).text

        assert re.search(r"<title>([^<]*)</title>", html)[1] == (
            "Agregar por partida · Control de Obra"
        )
        # Control: es el paso que se pidió.
        assert f'aria-label="Agregar por partida: paso {numero} de 4"' in html


def test_la_enviada_no_ofrece_ninguno_y_el_paso_a_mano_responde_404(client, g):
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("1"))
    requisiciones.enviar(g.residente, requisicion)
    client.force_login(g.residente)

    html = _requisicion(client, requisicion).text

    assert "data-agregar-por-partida" not in html
    assert "data-agregar-por-insumo" not in html
    # Control: es la pantalla de la requisición enviada.
    assert requisicion.folio in texto(elemento(html, "[data-titulo]"))
    assert _paso(client, requisicion).status_code == 404


def test_el_borrador_de_otro_residente_responde_404_y_el_suyo_abre_el_paso(client, g):
    otro = crear_usuario("otro-residente")
    asignar(otro, "residente", g.obra)
    ajeno = requisiciones.crear(otro, g.obra)
    suyo = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    assert _paso(client, ajeno).status_code == 404
    respuesta = _paso(client, suyo)
    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "[data-titulo-del-paso]")) == "¿Qué insumos?"


# La lista del paso 1.


def _lista(html: str) -> list[str]:
    """Cada insumo de la lista, como se lee: descripción · clave · lo por requisitar."""
    return [
        " · ".join(
            texto(elemento(fila, f"[{marca}]"))
            for marca in ("data-descripcion", "data-clave", "data-saldo")
        )
        for fila in elementos(elemento(html, "[data-lista-de-insumos]"), "[data-insumo]")
    ]


def _en_la_lista(html: str) -> set[int]:
    lista = elemento(html, "[data-lista-de-insumos]")
    return {int(pk) for pk in re.findall(r'data-insumo="(\d+)"', lista)}


def _fila(html: str, insumo) -> str:
    return elemento(elemento(html, "[data-lista-de-insumos]"), f"[data-insumo={insumo.pk}]")


def test_el_paso_lista_los_insumos_con_explosion_en_orden_de_clave(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador).text

    assert _lista(html) == [
        "Revolvedora · EQ-REV · Por requisitar en la obra: 7.8001 hora",
        "Arena · MAT-ARE · Por requisitar en la obra: 3.12 m3",
        "Cemento gris · MAT-CEM · Por requisitar en la obra: 195.6061 bulto",
    ]


def test_no_salen_la_mano_de_obra_la_herramienta_ni_el_que_ningun_presupuesto_usa(client, g):
    sin_uso = Insumo.objects.create(
        obra=g.obra, clave="MAT-CLA", descripcion="Clavo", unidad="kg", tipo=1, costo=40
    )
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador).text

    en_la_lista = _en_la_lista(html)
    for fuera in (g.insumo("MO-ALB"), g.insumo("HE-MEN"), sin_uso):
        assert fuera.pk not in en_la_lista
    assert "Clavo" not in html
    # Control: el cemento sí sale.
    assert g.insumo("MAT-CEM").pk in en_la_lista


def test_no_sale_el_que_ya_se_requisito_fuera_de_la_explosion(client, g):
    """El clavo, que ningún presupuesto usa, requisitado con motivo en una enviada: ya tiene saldo
    en la obra (explosión 0, por requisitar -2), pero no explosión."""
    clavo = Insumo.objects.create(
        obra=g.obra, clave="MAT-CLA", descripcion="Clavo", unidad="kg", tipo=1, costo=40
    )
    enviada = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(enviada, [g.muros(1)], clavo, D("2"), motivo="No viene en Opus")
    requisiciones.enviar(g.residente, enviada)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador).text

    assert clavo.pk not in _en_la_lista(html)
    # Control: los que sí tienen explosión salen.
    assert {g.insumo(c).pk for c in ("EQ-REV", "MAT-ARE", "MAT-CEM")} == _en_la_lista(html)


@pytest.mark.parametrize(
    "consulta",
    [
        {"insumo": "²"},
        {"insumo": "²", "lotes": "1"},
        {"insumo": "{cemento}", "lote": "²", "cantidades": "1"},
        {"insumo": "{cemento}", "presupuesto": "²", "cantidades": "1"},
    ],
)
def test_un_superindice_en_la_direccion_no_es_un_numero(client, g, consulta):
    """«²» es un dígito para `str.isdigit` pero no un número: se ignora como cualquier otra cosa
    que no lo es, en vez de tronar."""
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)
    cemento = g.insumo("MAT-CEM")
    consulta = {k: v.format(cemento=cemento.pk) for k, v in consulta.items()}

    respuesta = _paso(client, borrador, consulta)

    assert respuesta.status_code == 200
    titulo = texto(elemento(respuesta.text, "[data-titulo-del-paso]"))
    # Lo que no es un número no marca nada: el paso que lo pide vuelve a pedirlo.
    assert titulo == ("¿Qué insumos?" if "²" in consulta["insumo"] else "¿En qué lotes?")


def test_lo_que_el_borrador_ya_lleva_cuenta_en_lo_por_requisitar(client, g):
    cemento = g.insumo("MAT-CEM")
    borrador = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(borrador, [g.muros(1)], cemento, D("1"))
    client.force_login(g.residente)

    fila = _fila(_paso(client, borrador).text, cemento)

    assert texto(elemento(fila, "[data-saldo]")) == "Por requisitar en la obra: 194.6061 bulto"
    assert "data-agotado" not in fila


def test_el_insumo_sin_saldo_sale_agotado_y_se_puede_marcar(client, g):
    cemento = g.insumo("MAT-CEM")
    enviada = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(enviada, [g.muros(1)], cemento, D("195.60612"), motivo="Toda la obra")
    requisiciones.enviar(g.residente, enviada)
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador).text
    fila = _fila(html, cemento)

    assert texto(elemento(fila, "[data-saldo]")) == "Por requisitar en la obra: 0 bulto"
    assert "Agotado" in texto(elemento(fila, "[data-agotado]"))
    casilla = elemento(fila, "[data-casilla]")
    assert f'value="{cemento.pk}"' in casilla and "disabled" not in casilla
    # Control: la arena, con saldo, no sale agotada.
    assert "data-agotado" not in _fila(html, g.insumo("MAT-ARE"))


# «Continuar».


def _continuar(client, requisicion, *insumos):
    """«Continuar» del paso 1 con esos insumos marcados (o tecleados en la dirección)."""
    return _paso(client, requisicion, {"insumo": [i.pk for i in insumos], "lotes": "1"})


def _elegidos(html: str) -> list[str]:
    """Los insumos que el formulario del paso de lotes lleva a las cantidades, por clave."""
    formulario = elemento(html, "[data-lotes-por-insumo]")
    pks = re.findall(r'<input type="hidden" name="insumo" value="(\d+)"', formulario)
    return [Insumo.objects.get(pk=pk).clave for pk in pks]


def test_continuar_con_arena_y_cemento_los_lleva_al_paso_de_lotes(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    respuesta = _continuar(client, borrador, g.insumo("MAT-ARE"), g.insumo("MAT-CEM"))

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "[data-titulo-del-paso]")) == "¿En qué lotes?"
    assert _elegidos(respuesta.text) == ["MAT-ARE", "MAT-CEM"]


def test_continuar_con_los_tres_los_lleva_a_los_tres(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    respuesta = _continuar(
        client, borrador, g.insumo("MAT-CEM"), g.insumo("EQ-REV"), g.insumo("MAT-ARE")
    )

    assert _elegidos(respuesta.text) == ["EQ-REV", "MAT-ARE", "MAT-CEM"]


def test_continuar_sin_marcar_ninguno_se_queda_y_lo_dice(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    respuesta = _continuar(client, borrador)

    assert respuesta.status_code == 200
    assert texto(elemento(respuesta.text, "[data-titulo-del-paso]")) == "¿Qué insumos?"
    assert texto(elemento(respuesta.text, "[data-mensajes]")) == "Marca al menos un insumo."
    # Control: la lista sigue ahí.
    assert len(_lista(respuesta.text)) == 3


def test_abrir_el_paso_sin_continuar_no_pide_marcar(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador).text

    assert "Marca al menos un insumo." not in html
    # Control: la lista sí sale.
    assert len(_lista(html)) == 3


def test_sin_javascript_el_filtro_no_se_muestra_y_la_lista_sale_completa(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    html = _paso(client, borrador).text

    assert re.match(r"<div[^>]*\bhidden\b", elemento(html, "[data-filtro-de-insumos]"))
    assert "hidden" not in elemento(html, "[data-lista-de-insumos]")
    assert len(_lista(html)) == 3


def test_el_albanil_o_uno_de_otra_obra_tecleados_no_pasan_y_el_cemento_si(client, g):
    fresnos = arboleda(obra="Los Fresnos", sufijo="-f")  # las mismas claves, otra obra
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    respuesta = _continuar(
        client, borrador, g.insumo("MO-ALB"), fresnos.insumo("MAT-ARE"), g.insumo("MAT-CEM")
    )

    assert _elegidos(respuesta.text) == ["MAT-CEM"]


def test_solo_el_albanil_tecleado_se_queda_en_el_paso(client, g):
    borrador = requisiciones.crear(g.residente, g.obra)
    client.force_login(g.residente)

    respuesta = _continuar(client, borrador, g.insumo("MO-ALB"))

    assert texto(elemento(respuesta.text, "[data-titulo-del-paso]")) == "¿Qué insumos?"
    assert texto(elemento(respuesta.text, "[data-mensajes]")) == "Marca al menos un insumo."
