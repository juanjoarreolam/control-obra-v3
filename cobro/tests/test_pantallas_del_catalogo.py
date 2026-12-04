"""Pantallas del catálogo del contrato (#202): control de obra captura los conceptos, los liga a
posiciones y a planos y cierra el catálogo original; quien ve estimaciones al cliente consulta el
catálogo y las unidades terminadas; nadie más ve sus precios (ADR 0004)."""

import datetime
from decimal import Decimal as D

import pytest
from django.urls import reverse

from avance.tests.utiles import el_maistro
from cobro import catalogo, contratos
from cobro.models import PlanoDeConjunto
from cobro.tests.utiles import contrato
from cuentas.models import Rol
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.tests.utiles import prototipo_de_cuatro_niveles
from tests.elementos import elemento
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

PRECIO = D("987654.32")  # el P.A. del concepto: un monto que no aparece por casualidad


@pytest.fixture
def obra():
    return crear_obra()


def _con(clave, obra, nombre=None):
    usuario = crear_usuario(nombre or clave)
    asignar(usuario, clave, obra)
    return usuario


@pytest.fixture
def control(obra):
    return _con("control-de-obra", obra, "control")


@pytest.fixture
def presupuesto(obra, control):
    return prototipo_de_cuatro_niveles(obra, control, edificios=3)


@pytest.fixture
def muros(presupuesto):
    return {p.nombre: p for p in vigente.posiciones(presupuesto)}


@pytest.fixture
def del_valle(obra, control, presupuesto):
    elegido = contrato(obra, quien=control)
    contratos.agregar_lotes(elegido, vigente.lotes(presupuesto))
    return elegido


def _concepto(elegido, quien, clave="4.2.1", **datos):
    datos = {
        "grupo": "4.2 Obra civil",
        "descripcion": "Muros de planta baja",
        "unidad": "NIVEL",
        "cantidad": D("60"),
        "precio_alzado": PRECIO,
        "unidad_de_conteo": "nivel",
        **datos,
    }
    return catalogo.agregar(quien, elegido, clave=clave, **datos)


def _convenio(elegido, quien):
    return contratos.agregar_convenio(
        quien,
        elegido,
        numero="CM-07",
        fecha=datetime.date(2027, 3, 1),
        inicio=datetime.date(2026, 10, 1),
        fin=datetime.date(2027, 12, 31),
        monto=None,
        tipos=["catalogo"],
        descripcion="Ajuste del catálogo",
    )


def _pantallas(del_valle, concepto) -> list[str]:
    return [
        reverse("cobro:catalogo", args=[del_valle.pk]),
        reverse("cobro:concepto", args=[concepto.pk]),
        reverse("cobro:unidades", args=[del_valle.pk]),
    ]


def test_control_de_obra_captura_un_concepto_en_el_catalogo(client, control, del_valle):
    client.force_login(control)
    vista = client.get(reverse("cobro:contrato", args=[del_valle.pk])).text
    assert reverse("cobro:catalogo", args=[del_valle.pk]) in vista

    respuesta = client.post(
        reverse("cobro:catalogo", args=[del_valle.pk]),
        {
            "clave": "4.2.1",
            "grupo": "4.2 Obra civil",
            "descripcion": "Muros de planta baja",
            "unidad": "NIVEL",
            "cantidad": "60",
            "precio_alzado": "987654.32",
            "unidad_de_conteo": "nivel",
        },
    )

    (nuevo,) = catalogo.de(del_valle)
    assert respuesta.status_code == 302
    assert respuesta.url == reverse("cobro:concepto", args=[nuevo.pk])
    html = client.get(reverse("cobro:catalogo", args=[del_valle.pk])).text
    # «4.2 Obra civil» también es el ejemplo de ayuda del campo Grupo: se busca en el renglón y
    # en el grupo que lo encabeza.
    renglon = elemento(html, f"[data-concepto={nuevo.pk}]")
    assert "Muros de planta baja" in renglon
    assert renglon in elemento(html, '[data-grupo="4.2 Obra civil"]')
    assert muestra_monto(renglon, PRECIO)
    assert "Cerrar catálogo original" in html


def test_contabilidad_consulta_el_catalogo_y_las_unidades_pero_no_los_captura(
    client, obra, control, del_valle
):
    concepto = _concepto(del_valle, control)
    client.force_login(_con("contabilidad", obra))

    html = client.get(reverse("cobro:catalogo", args=[del_valle.pk])).text
    del_concepto = client.get(reverse("cobro:concepto", args=[concepto.pk])).text
    alta = client.post(reverse("cobro:catalogo", args=[del_valle.pk]), {"clave": "9"})
    cerrar = client.post(reverse("cobro:cerrar_catalogo", args=[del_valle.pk]))

    assert muestra_monto(html, PRECIO) and muestra_monto(del_concepto, PRECIO)
    assert "Nuevo concepto" not in html and "Cerrar catálogo original" not in html
    assert "Guardar posiciones" not in del_concepto
    assert client.get(reverse("cobro:unidades", args=[del_valle.pk])).status_code == 200
    assert alta.status_code == cerrar.status_code == 403
    assert catalogo.de(del_valle) == [concepto]


@pytest.mark.parametrize("clave", ["residente", "almacenista", "compras"])
def test_quien_no_ve_estimaciones_al_cliente_no_entra_ni_ve_precios(
    client, obra, control, del_valle, clave
):
    concepto = _concepto(del_valle, control)
    client.force_login(_con(clave, obra))

    for url in _pantallas(del_valle, concepto):
        respuesta = client.get(url)
        assert respuesta.status_code == 403, url
        assert not muestra_monto(respuesta, PRECIO), url


def test_preparar_sin_ver_estimaciones_no_captura_el_catalogo(client, obra, control, del_valle):
    concepto = _concepto(del_valle, control)
    Rol.objects.create(
        clave="solo-prepara", nombre="Solo prepara", permisos=["estimaciones.preparar"]
    )
    client.force_login(_con("solo-prepara", obra))

    for url in _pantallas(del_valle, concepto):
        assert client.get(url).status_code == 403, url
    assert client.post(reverse("cobro:cerrar_catalogo", args=[del_valle.pk])).status_code == 403


def test_con_el_catalogo_cerrado_el_cambio_pide_convenio_y_queda_en_el_historial(
    client, control, del_valle
):
    concepto = _concepto(del_valle, control)
    client.force_login(control)
    client.post(reverse("cobro:cerrar_catalogo", args=[del_valle.pk]))
    cm = _convenio(del_valle, control)
    datos = {
        "clave": "4.2.1",
        "grupo": "4.2 Obra civil",
        "descripcion": "Muros de planta baja",
        "unidad": "NIVEL",
        "cantidad": "64",
        "precio_alzado": "987654.32",
        "unidad_de_conteo": "nivel",
    }

    sin_convenio = client.post(reverse("cobro:concepto", args=[concepto.pk]), datos)
    con_convenio = client.post(
        reverse("cobro:concepto", args=[concepto.pk]), {**datos, "convenio": cm.pk}
    )
    html = client.get(reverse("cobro:concepto", args=[concepto.pk])).text

    assert sin_convenio.status_code == 200
    assert "cita el convenio modificatorio" in sin_convenio.text
    assert con_convenio.status_code == 302
    # La etiqueta del campo y la opción «Convenio CM-07» del formulario repiten los textos: se
    # busca en el renglón del historial.
    cambio = elemento(html, "[data-cambio]")
    assert '<td data-etiqueta="Qué">Cantidad contractual</td>' in cambio
    assert '<td data-etiqueta="Antes">60</td>' in cambio
    assert '<td data-etiqueta="Después">64</td>' in cambio
    assert '<td data-etiqueta="Convenio"><span class="folio">CM-07</span></td>' in cambio
    assert (
        "Cerrar catálogo original"
        not in client.get(reverse("cobro:catalogo", args=[del_valle.pk])).text
    )


def test_ligar_una_posicion_de_otro_concepto_lo_rechaza_con_su_nombre(
    client, control, del_valle, muros
):
    planta_baja = _concepto(del_valle, control)
    otro = _concepto(del_valle, control, clave="4.2.2", descripcion="Muros de N1")
    catalogo.ligar(planta_baja, [muros["Muro PB"].clave])
    client.force_login(control)

    pantalla = client.get(reverse("cobro:concepto", args=[otro.pk])).text
    respuesta = client.post(
        reverse("cobro:posiciones", args=[otro.pk]),
        {"posicion": [muros["Muro PB"].clave, muros["Muro N1"].clave]},
        follow=True,
    )

    assert "Muro N1" in pantalla and "ligada a «4.2.1 Muros de planta baja»" in pantalla
    assert "ya está ligada a «4.2.1 Muros de planta baja»" in respuesta.text
    assert catalogo.ligadas(otro) == []


def test_control_de_obra_liga_y_desliga_posiciones_y_asigna_planos(
    client, control, del_valle, muros
):
    concepto = _concepto(del_valle, control)
    plano = PlanoDeConjunto.objects.create(
        contrato=del_valle,
        nombre="Conjunto norte",
        archivo="planos/conjunto-norte.pdf",
        subido_por=control,
        subido_en="2026-10-19T12:00Z",
    )
    client.force_login(control)
    url = reverse("cobro:posiciones", args=[concepto.pk])

    client.post(url, {"posicion": [muros["Muro PB"].clave, muros["Muro N1"].clave]})
    client.post(url, {"posicion": [muros["Muro N1"].clave]})
    client.post(reverse("cobro:planos_del_concepto", args=[concepto.pk]), {"plano": [plano.pk]})

    assert [p.nombre for p in catalogo.ligadas(concepto)] == ["Muro N1"]
    assert list(concepto.planos.all()) == [plano]
    html = client.get(reverse("cobro:catalogo", args=[del_valle.pk])).text
    assert "Conjunto norte" in html


def test_con_61_unidades_terminadas_y_60_contractuales_la_vista_avisa_y_no_bloquea(
    client, archivos_en_memoria
):
    obra = crear_obra("Valle del Sur")
    control = _con("control-de-obra", obra, "control-sur")
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=16)
    del_valle = contrato(obra, quien=control)
    lotes = vigente.lotes(presupuesto)
    contratos.agregar_lotes(del_valle, lotes)
    posiciones = vigente.posiciones(presupuesto)
    concepto = _concepto(del_valle, control, cantidad=D("60"))
    catalogo.ligar(concepto, [p.clave for p in posiciones])
    # Quince edificios completos (60 niveles) y la planta baja del último: 61.
    completos = {lote.pk for lote in lotes[:15]}
    cargos = [p for posicion in posiciones for p in posicion.partidas if p.lote_id in completos]
    cargos.append(next(p for p in posiciones[0].partidas if p.lote_id == lotes[15].pk))
    capturar_con_foto(archivos_en_memoria, control, obra, cargos, 100, maistro=el_maistro(obra))
    client.force_login(_con("contabilidad", obra, "contabilidad-sur"))

    respuesta = client.get(reverse("cobro:unidades", args=[del_valle.pk]))

    assert respuesta.status_code == 200
    assert "61 de 60" in respuesta.text
    assert "Rebasa la cantidad contractual" in respuesta.text
    # «Entrega de Edificio 1» también está en «… 10» a «… 16»: se busca en el renglón de su lote.
    primero = elemento(respuesta.text, f"[data-lote={lotes[0].pk}]")
    assert "<strong>Entrega de Edificio 1</strong>" in primero and "PB, N1, N2, N3" in primero
    ultimo = elemento(respuesta.text, f"[data-lote={lotes[15].pk}]")
    assert "<strong>Entrega de Edificio 16</strong>" in ultimo
    assert '<td data-etiqueta="Cuáles">PB</td>' in ultimo


def test_la_vista_de_unidades_no_avisa_sin_rebasar_y_avisa_las_posiciones_sin_nivel(
    client, obra, control, presupuesto, del_valle, muros
):
    rama_modelo_n3 = next(p for p in muros["Muro N3"].partidas if p.pk == muros["Muro N3"].clave)
    partidas.etiquetar(control, presupuesto, {rama_modelo_n3: ""})
    concepto = _concepto(del_valle, control)
    catalogo.ligar(concepto, [muros["Muro PB"].clave, muros["Muro N3"].clave])
    client.force_login(control)

    html = client.get(reverse("cobro:unidades", args=[del_valle.pk])).text

    assert "0 de 60" in html
    assert "Rebasa la cantidad contractual" not in html
    assert "Muro N3" in html and "sin nivel" in html
