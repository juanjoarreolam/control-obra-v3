"""Pantallas de las estimaciones al cliente (#204): control de obra arma y prepara el borrador
(periodo, unidades, conceptos a mano, fotos y carátula); quien ve estimaciones al cliente
consulta la lista, el resumen y la carátula; nadie más ve sus montos (ADR 0004)."""

import datetime
import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

import archivos
from avance import capturas
from avance.tests.utiles import el_maistro
from cobro import borradores, caratula, estimaciones
from cobro.models import EstimacionAlCliente
from cobro.tests.utiles import a_mano, capturar, emitir, en_la_estimacion, ligado
from cuentas.models import Rol
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import asignar, crear_usuario
from tests.elementos import elemento, elementos, texto
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

PRECIO = D("987654.32")  # el P.A. del concepto a mano: un monto que no aparece por casualidad


def _con(clave, obra, nombre=None):
    usuario = crear_usuario(nombre or clave)
    asignar(usuario, clave, obra)
    return usuario


@pytest.fixture
def banqueta(control, del_valle):
    return a_mano(del_valle, control, precio=PRECIO)


@pytest.fixture
def borrador(control, del_valle, banqueta):
    elegido = borradores.crear(control, del_valle)
    borradores.a_mano(elegido, banqueta, volumen=D("1"), renglones=[("Calle Pino", D("1"))])
    return elegido


def _consultas(del_valle, borrador) -> list[str]:
    return [
        reverse("cobro:estimaciones", args=[del_valle.pk]),
        reverse("cobro:estimacion", args=[borrador.pk]),
    ]


def _capturas(borrador, banqueta) -> list[str]:
    return [
        reverse("cobro:borrador", args=[borrador.pk]),
        reverse("cobro:a_mano", args=[borrador.pk, banqueta.pk]),
        reverse("cobro:caratula", args=[borrador.pk]),
    ]


def test_control_de_obra_arma_el_borrador_desde_la_lista(client, control, del_valle, banqueta):
    client.force_login(control)
    lista = client.get(reverse("cobro:estimaciones", args=[del_valle.pk]))
    assert "Armar la siguiente estimación" in lista.text

    respuesta = client.post(reverse("cobro:crear_borrador", args=[del_valle.pk]))

    nuevo = EstimacionAlCliente.objects.get()
    assert respuesta.url == reverse("cobro:borrador", args=[nuevo.pk])
    otra = client.post(reverse("cobro:crear_borrador", args=[del_valle.pk]), follow=True)
    assert "ya tiene un borrador" in otra.text
    assert EstimacionAlCliente.objects.count() == 1


def test_control_de_obra_ve_los_montos_en_cada_pantalla(
    client, control, del_valle, banqueta, borrador
):
    client.force_login(control)

    for url in [*_consultas(del_valle, borrador), *_capturas(borrador, banqueta)]:
        respuesta = client.get(url)
        assert respuesta.status_code == 200, url
        assert muestra_monto(respuesta, PRECIO), url


def test_contabilidad_consulta_pero_no_prepara(
    client, obra, control, del_valle, banqueta, borrador
):
    # A quien prepara, la lista le ofrece seguir con el borrador y el resumen, prepararlo: son
    # las únicas ligas al borrador en esas pantallas.
    al_borrador = reverse("cobro:borrador", args=[borrador.pk])
    client.force_login(control)
    lista, resumen = (client.get(url).text for url in _consultas(del_valle, borrador))
    assert "Seguir con el borrador de la 1" in lista and al_borrador in lista
    assert "Preparar el borrador" in resumen and al_borrador in resumen
    client.force_login(_con("contabilidad", obra))

    for url in _consultas(del_valle, borrador):
        respuesta = client.get(url)
        assert respuesta.status_code == 200, url
        assert muestra_monto(respuesta, PRECIO), url
        assert "Seguir con el borrador" not in respuesta.text, url
        assert "Preparar el borrador" not in respuesta.text, url
        assert al_borrador not in respuesta.text, url
    for url in [
        *_capturas(borrador, banqueta),
        reverse("cobro:fotos", args=[borrador.pk, banqueta.pk]),
    ]:
        assert client.get(url).status_code == 403, url
    assert client.post(reverse("cobro:crear_borrador", args=[del_valle.pk])).status_code == 403
    assert client.post(reverse("cobro:subida_de_foto", args=[borrador.pk])).status_code == 403


@pytest.mark.parametrize("clave", ["residente", "almacenista", "compras"])
def test_quien_no_ve_estimaciones_al_cliente_no_entra_ni_ve_montos(
    client, obra, del_valle, banqueta, borrador, clave
):
    client.force_login(_con(clave, obra))

    for url in [
        *_consultas(del_valle, borrador),
        *_capturas(borrador, banqueta),
        reverse("cobro:fotos", args=[borrador.pk, banqueta.pk]),
    ]:
        respuesta = client.get(url)
        assert respuesta.status_code == 403, url
        assert not muestra_monto(respuesta, PRECIO), url


def test_preparar_sin_ver_estimaciones_no_entra(client, obra, del_valle, banqueta, borrador):
    Rol.objects.create(
        clave="solo-prepara", nombre="Solo prepara", permisos=["estimaciones.preparar"]
    )
    client.force_login(_con("solo-prepara", obra))

    for url in [*_consultas(del_valle, borrador), *_capturas(borrador, banqueta)]:
        assert client.get(url).status_code == 403, url


def test_una_emitida_se_consulta_pero_ya_no_se_prepara(
    client, control, del_valle, banqueta, borrador
):
    emitir(borrador)
    client.force_login(control)

    resumen = client.get(reverse("cobro:estimacion", args=[borrador.pk]))

    assert muestra_monto(resumen, PRECIO)
    assert "Preparar el borrador" not in resumen.text
    for url in _capturas(borrador, banqueta):
        assert client.get(url).status_code == 404, url


def test_el_periodo_se_guarda_y_uno_al_reves_se_rechaza(client, control, borrador):
    client.force_login(control)
    url = reverse("cobro:borrador", args=[borrador.pk])
    propuesto = (borrador.inicio, borrador.fin, borrador.viviendas)

    al_reves = client.post(url, {"inicio": "2026-10-15", "fin": "2026-10-01", "viviendas": ""})

    assert "no puede ser antes de su inicio" in al_reves.text
    borrador.refresh_from_db()
    assert (borrador.inicio, borrador.fin, borrador.viviendas) == propuesto

    # Un periodo que no es quincena: ningún borrador lo propone, sea el día que sea.
    bien = client.post(url, {"inicio": "2026-10-03", "fin": "2026-10-17", "viviendas": "7"})

    assert bien.status_code == 302
    borrador.refresh_from_db()
    assert (borrador.inicio, borrador.fin, borrador.viviendas) == (
        datetime.date(2026, 10, 3),
        datetime.date(2026, 10, 17),
        7,
    )


def test_las_unidades_desmarcadas_quedan_excluidas(
    client, obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    concepto = ligado(del_valle, control, "nivel", [muros["Muro PB"], muros["Muro N1"]])
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"], muros["Muro N1"]])
    elegido = borradores.crear(control, del_valle)
    client.force_login(control)
    pb, n1 = f"{lotes[0].pk}|PB|", f"{lotes[0].pk}|N1|"
    assert pb in client.get(reverse("cobro:borrador", args=[elegido.pk])).text

    client.post(
        reverse("cobro:unidades_del_borrador", args=[elegido.pk, concepto.pk]),
        {"mostrada": [pb, n1], "unidad": [pb]},
    )

    (del_concepto,) = estimaciones.de(elegido).conceptos
    assert [u.etiqueta for u in del_concepto.unidades] == ["PB"]
    assert [u.etiqueta for u in del_concepto.excluidas] == ["N1"]
    html = client.get(reverse("cobro:borrador", args=[elegido.pk])).text
    assert "excluida" in html


def test_a_mano_con_renglones_que_no_suman_no_se_guarda(client, control, banqueta, borrador):
    client.force_login(control)
    url = reverse("cobro:a_mano", args=[borrador.pk, banqueta.pk])

    mal = client.post(url, {"volumen": "10", "donde": ["Calle Pino", ""], "cantidad": ["4", ""]})
    bien = client.post(
        url,
        {"volumen": "10", "donde": ["Calle Pino", "Calle Roble"], "cantidad": ["4", "6"]},
    )

    assert mal.status_code == 200 and "suman 4" in mal.text
    assert bien.status_code == 302
    (del_concepto,) = estimaciones.de(borrador).conceptos
    assert del_concepto.de_esta == D("10")
    resumen = client.get(reverse("cobro:estimacion", args=[borrador.pk])).text
    assert "Calle Roble" in resumen


def test_la_caratula_pide_motivo_y_captura_liberaciones_y_deducciones(
    client, control, del_valle, borrador
):
    client.force_login(control)

    sin_motivo = client.post(
        reverse("cobro:retencion", args=[borrador.pk]), {"monto": "0", "motivo": ""}, follow=True
    )
    client.post(
        reverse("cobro:retencion", args=[borrador.pk]), {"monto": "0", "motivo": "No aplica"}
    )
    client.post(
        reverse("cobro:renglones", args=[borrador.pk]),
        {"tipo": "liberacion", "texto": "Libera la retención de junio", "monto": "250"},
    )
    client.post(
        reverse("cobro:renglones", args=[borrador.pk]),
        {"tipo": "deduccion", "texto": "Agua", "monto": "500"},
    )

    assert "escribe el motivo" in sin_motivo.text
    borrador.refresh_from_db()
    fila = caratula.de(borrador).actual
    assert (fila.retencion.aplicada, fila.deducciones) == (D("0.00"), D("500.00"))
    # La liberación es retención negativa: la retención sobrescrita en 0 menos los 250.
    assert fila.retenciones == D("-250.00")
    html = client.get(reverse("cobro:caratula", args=[borrador.pk])).text
    assert "Agua" in html and "No aplica" in html
    assert "Libera la retención de junio" in html


def test_la_amortizacion_se_sobrescribe_por_anticipo(client, control, del_valle, borrador):
    from cobro import contratos

    anticipo = contratos.agregar_anticipo(
        del_valle, numero="A-1", fecha=datetime.date(2026, 10, 1), monto=D("1000000")
    )
    client.force_login(control)
    assert "Anticipo A-1" in client.get(reverse("cobro:caratula", args=[borrador.pk])).text

    client.post(
        reverse("cobro:amortizacion", args=[borrador.pk]),
        {"adelanto": anticipo.pk, "monto": "1234.56", "motivo": "Acuerdo"},
    )

    (amortizacion,) = caratula.de(borrador).actual.amortizaciones
    assert (amortizacion.sobrescrita, amortizacion.motivo) == (D("1234.56"), "Acuerdo")


def test_la_foto_compartida_ya_elegida_sale_marcada_aunque_apunte_a_la_otra_partida(
    client, obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    """Una captura de dos partidas del concepto deja dos fotos con la misma clave; la página
    propone una sola (la de la captura más reciente). Si la elegida apunta a la otra (se eligió
    cuando su unidad era la única en el borrador), igual sale con palomita."""
    concepto = ligado(del_valle, control, "nivel", [muros["Muro PB"], muros["Muro N1"]])
    pb = {p.pk for p in muros["Muro PB"].partidas}
    cargos = [
        p
        for nombre in ("Muro PB", "Muro N1")
        for p in muros[nombre].partidas
        if p.lote_id == lotes[0].pk
    ]
    (temprana,) = capturar_con_foto(
        archivos_en_memoria, control, obra, cargos[:1], 50, maistro=el_maistro(obra)
    )
    creadas = capturar_con_foto(
        archivos_en_memoria, control, obra, cargos, 100, maistro=el_maistro(obra)
    )
    representante, otra = sorted(
        (c.fotos.get() for c in creadas), key=lambda f: f.captura_id, reverse=True
    )
    assert representante.clave == otra.clave
    nivel = "PB" if representante.captura.partida_id in pb else "N1"
    borrador = borradores.crear(control, del_valle)
    borradores.elegir_unidades(borrador, concepto, excluidas=[(lotes[0], nivel, "")])
    borradores.elegir_fotos(borrador, concepto, [otra])
    borradores.elegir_unidades(borrador, concepto, incluidas=[(lotes[0], nivel, "")])
    (elegida,) = en_la_estimacion(borrador, concepto).fotos
    assert elegida.de_avance_id == otra.pk
    client.force_login(control)

    html = client.get(reverse("cobro:fotos", args=[borrador.pk, concepto.pk])).text

    assert re.search(r"\bchecked\b", elemento(html, f"[data-propuesta={representante.pk}]"))
    # Control positivo: la foto de la otra captura, que no se eligió, sale sin palomita.
    assert not re.search(
        r"\bchecked\b", elemento(html, f"[data-propuesta={temprana.fotos.get().pk}]")
    )
    assert not elementos(html, f"[data-propuesta={otra.pk}]")  # la otra fila no se propone aparte


def test_las_fotos_se_eligen_y_se_suben_desde_el_borrador(
    client, obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    concepto = ligado(del_valle, control, "edificio", [muros["Muro PB"]])
    (partida,) = [p for p in muros["Muro PB"].partidas if p.lote_id == lotes[0].pk]
    subida = archivos.subida(capturas.prefijo_de_fotos(obra), "image/jpeg", 4)
    archivos_en_memoria.subir(subida.url, b"\xff\xd8\xff\x00", subida.cabeceras)
    (captura,) = capturas.capturar(
        control, obra, [partida], 100, fotos=[subida.ficha], maistro=el_maistro(obra)
    )
    foto = captura.fotos.get()
    elegido = borradores.crear(control, del_valle)
    client.force_login(control)
    url = reverse("cobro:fotos", args=[elegido.pk, concepto.pk])
    assert "sin foto" in client.get(reverse("cobro:borrador", args=[elegido.pk])).text

    assert foto.clave in client.get(url).text
    client.post(url, {"foto": [foto.pk]})
    nueva = client.post(
        reverse("cobro:subida_de_foto", args=[elegido.pk]), {"tipo": "image/jpeg", "tamano": 4}
    ).json()
    archivos_en_memoria.subir(nueva["url"], b"\xff\xd8\xff\x01", nueva["cabeceras"])
    client.post(
        reverse("cobro:subir_fotos", args=[elegido.pk, concepto.pk]), {"foto": [nueva["ficha"]]}
    )

    (del_concepto,) = estimaciones.de(elegido).conceptos
    assert [f.de_avance_id for f in del_concepto.fotos] == [foto.pk, None]
    assert not del_concepto.sin_foto
    assert "sin foto" not in client.get(reverse("cobro:borrador", args=[elegido.pk])).text


def test_el_pie_de_la_foto_dice_el_porcentaje_de_su_captura_con_cualquier_entero(
    client, obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    """El Muro PB del Edificio 1 se captura al 40 % y después al 100 %, cada vez con su foto: la
    unidad cuenta y las dos fotos se proponen, cada una con el % de su captura (#22)."""
    concepto = ligado(del_valle, control, "edificio", [muros["Muro PB"]])
    (partida,) = [p for p in muros["Muro PB"].partidas if p.lote_id == lotes[0].pk]
    (al_40,) = capturar_con_foto(
        archivos_en_memoria, control, obra, [partida], 40, maistro=el_maistro(obra)
    )
    (al_100,) = capturar_con_foto(
        archivos_en_memoria, control, obra, [partida], 100, maistro=el_maistro(obra)
    )
    borrador = borradores.crear(control, del_valle)
    client.force_login(control)

    html = client.get(reverse("cobro:fotos", args=[borrador.pk, concepto.pk])).text

    def pie(captura) -> str:
        return texto(
            elemento(elemento(html, f"[data-propuesta={captura.fotos.get().pk}]"), "[data-pie]")
        )

    assert pie(al_40).endswith("· 40 %")
    assert pie(al_100).endswith("· 100 %")
