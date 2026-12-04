"""Las fotos de cada concepto de la estimación al cliente (#204): la app propone las del avance
capturado de sus unidades en el borrador; control de obra elige cuáles salen y sube otras. Los
conceptos estimados sin foto o sin plano se marcan (no bloquean el borrador)."""

import datetime
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

import archivos
from avance import capturas
from avance.models import FotoDeAvance
from avance.tests.utiles import el_maistro
from cobro import borradores, catalogo, contratos, emision, estimaciones
from cobro.models import FotoDeLaEstimacion, PlanoDeConjunto
from cobro.tests.imagenes import png, tamanos_de_imagenes
from cobro.tests.utiles import (
    a_mano,
    capturar,
    contrato,
    emitir,
    en_la_estimacion,
    firmantes_y_planos,
    ligado,
)
from tests.elementos import elemento
from tests.fotos_de_avance import capturar_con_foto, foto_de_avance

pytestmark = pytest.mark.django_db

FOTO = b"\xff\xd8\xff muro"


def foto_suelta(estimacion, doble) -> str:
    subida = archivos.subida(borradores.prefijo_de_fotos(estimacion), "image/jpeg", len(FOTO))
    doble.subir(subida.url, FOTO, subida.cabeceras)
    return subida.ficha


def con_foto(obra, control, lote, posicion, doble, paso=100, **foto):
    """Captura la partida de la posición en el lote con una foto; devuelve la foto. `foto`: lo que
    cambia de `foto_de_avance` (`contenido=`, si se va a emitir: el PDF pide una imagen real)."""
    (partida,) = [p for p in posicion.partidas if p.lote_id == lote.pk]
    (captura,) = capturas.capturar(
        control,
        obra,
        [partida],
        paso,
        motivo="Corrección",
        fotos=[foto_de_avance(doble, obra, **foto)],
        maistro=el_maistro(obra),
    )
    return captura.fotos.get()


def test_propone_las_fotos_del_avance_capturado_de_sus_unidades(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    concepto = ligado(del_valle, control, "nivel", [muros["Muro PB"], muros["Muro N1"]])
    a_la_mitad = con_foto(obra, control, lotes[0], muros["Muro PB"], archivos_en_memoria, 50)
    terminada = con_foto(obra, control, lotes[0], muros["Muro PB"], archivos_en_memoria)
    con_foto(obra, control, lotes[0], muros["Muro N1"], archivos_en_memoria, 75)  # no terminada
    con_foto(obra, control, lotes[1], muros["Muro PB"], archivos_en_memoria)
    borrador = borradores.crear(control, del_valle)
    borradores.elegir_unidades(borrador, concepto, excluidas=[(lotes[1], "PB", "")])

    propuestas = estimaciones.fotos_propuestas(borrador, concepto)

    # Las del PB del Edificio 1, la unidad que entra; la de Edificio 2 está excluida.
    assert propuestas == [terminada, a_la_mitad]


def test_las_elegidas_salen_y_se_cambian(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    concepto = ligado(del_valle, control, "edificio", [muros["Muro PB"]])
    primera = con_foto(obra, control, lotes[0], muros["Muro PB"], archivos_en_memoria, 50)
    segunda = con_foto(obra, control, lotes[0], muros["Muro PB"], archivos_en_memoria)
    borrador = borradores.crear(control, del_valle)

    borradores.elegir_fotos(borrador, concepto, [primera, segunda])
    borradores.elegir_fotos(borrador, concepto, [segunda])

    assert [f.de_avance for f in en_la_estimacion(borrador, concepto).fotos] == [segunda]


def test_no_se_elige_una_foto_que_no_es_de_sus_unidades(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    concepto = ligado(del_valle, control, "edificio", [muros["Muro PB"]])
    capturar(archivos_en_memoria, obra, control, lotes[0], [muros["Muro PB"]])
    ajena = con_foto(obra, control, lotes[1], muros["Muro N1"], archivos_en_memoria)
    borrador = borradores.crear(control, del_valle)

    with pytest.raises(borradores.EstimacionRechazada, match="no es del avance de") as rechazo:
        borradores.elegir_fotos(borrador, concepto, [ajena])
    assert "validado" not in str(rechazo.value)


def test_una_foto_compartida_por_dos_partidas_del_concepto_se_propone_una_vez(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    concepto = ligado(del_valle, control, "edificio", [muros["Muro PB"], muros["Muro N1"]])
    de_otra_captura = con_foto(obra, control, lotes[0], muros["Muro PB"], archivos_en_memoria, 50)
    cargos = [p for nombre in ("Muro PB", "Muro N1") for p in muros[nombre].partidas]
    cargos = [p for p in cargos if p.lote_id == lotes[0].pk]
    creadas = capturar_con_foto(
        archivos_en_memoria, control, obra, cargos, 100, maistro=el_maistro(obra)
    )
    (compartida,) = {f.clave for c in creadas for f in c.fotos.all()}
    borrador = borradores.crear(control, del_valle)

    propuestas = estimaciones.fotos_propuestas(borrador, concepto)

    assert [f.clave for f in propuestas] == [compartida, de_otra_captura.clave]


def test_una_foto_compartida_por_dos_conceptos_cuenta_en_los_dos(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    """Una captura de dos partidas deja una fila de la foto en cada una, y cada concepto liga una:
    la propuesta de cada uno es la fila de su partida."""
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    de_pb = ligado(del_valle, control, "edificio", [pb])
    de_n1 = ligado(del_valle, control, "edificio", [n1], clave="4.2.2")
    cargos = [p for posicion in (pb, n1) for p in posicion.partidas if p.lote_id == lotes[0].pk]
    capturar_con_foto(archivos_en_memoria, control, obra, cargos, 100, maistro=el_maistro(obra))
    borrador = borradores.crear(control, del_valle)
    (fila_de_pb,) = estimaciones.fotos_propuestas(borrador, de_pb)
    (fila_de_n1,) = estimaciones.fotos_propuestas(borrador, de_n1)
    assert fila_de_pb.clave == fila_de_n1.clave
    assert fila_de_pb.pk != fila_de_n1.pk

    borradores.elegir_fotos(borrador, de_pb, [fila_de_pb])
    borradores.elegir_fotos(borrador, de_n1, [fila_de_n1])

    assert _contadas(borrador, de_pb) == [fila_de_pb.clave]
    assert _contadas(borrador, de_n1) == [fila_de_n1.clave]


def _lecturas_de_fotos_de_avance(hechas) -> int:
    """Cuántas de esas consultas leen las fotos de avance."""
    return sum(f'FROM "{FotoDeAvance._meta.db_table}"' in q["sql"] for q in hechas)


def test_las_fotos_propuestas_de_todos_los_conceptos_salen_de_una_sola_consulta(
    client, obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    posiciones = [muros[nombre] for nombre in ("Muro PB", "Muro N1", "Muro N2")]
    conceptos = [
        ligado(del_valle, control, "edificio", [posicion], clave=f"4.2.{numero}")
        for numero, posicion in enumerate(posiciones, start=1)
    ]
    fotos = [con_foto(obra, control, lotes[0], p, archivos_en_memoria) for p in posiciones]
    borrador = borradores.crear(control, del_valle)
    for concepto, foto in zip(conceptos, fotos, strict=True):
        borradores.elegir_fotos(borrador, concepto, [foto])

    with CaptureQueriesContext(connection) as hechas:
        contenido = estimaciones.de(borrador)

    assert _lecturas_de_fotos_de_avance(hechas) == 1
    # Cada concepto se queda con la suya: no pasa porque se hayan soltado.
    assert [[f.clave for f in c.fotos] for c in contenido.conceptos if c.fotos] == [
        [foto.clave] for foto in fotos
    ]

    # La pantalla de fotos de un concepto no vuelve a leer las suyas.
    client.force_login(control)
    with CaptureQueriesContext(connection) as hechas:
        pantalla = client.get(reverse("cobro:fotos", args=[borrador.pk, conceptos[0].pk]))

    assert _lecturas_de_fotos_de_avance(hechas) == 1
    assert [f.clave for f, _, elegida in pantalla.context["propuestas"] if elegida] == [
        fotos[0].clave
    ]


def test_se_suben_otras_y_una_ficha_no_sirve_dos_veces(control, del_valle, archivos_en_memoria):
    banqueta = a_mano(del_valle, control)
    borrador = borradores.crear(control, del_valle)
    ficha = foto_suelta(borrador, archivos_en_memoria)

    (subida,) = borradores.subir_fotos(borrador, banqueta, [ficha])

    assert subida.clave in archivos_en_memoria.objetos
    assert [f.clave for f in en_la_estimacion(borrador, banqueta).fotos] == [subida.clave]
    with pytest.raises(borradores.EstimacionRechazada, match="ya se usó"):
        borradores.subir_fotos(borrador, banqueta, [ficha])
    borradores.quitar_foto(subida)
    assert en_la_estimacion(borrador, banqueta).fotos == []


def test_los_conceptos_estimados_sin_foto_o_sin_plano_se_marcan(
    control, del_valle, archivos_en_memoria
):
    banqueta = a_mano(del_valle, control)  # con foto y con plano
    guarnicion = a_mano(del_valle, control, clave="9.2")  # con foto y sin plano
    a_mano(del_valle, control, clave="9.3")  # sin volumen: no se marca
    rampa = a_mano(del_valle, control, clave="9.4")  # con plano y sin foto
    plano = PlanoDeConjunto.objects.create(
        contrato=del_valle,
        nombre="Conjunto",
        archivo="planos/conjunto.pdf",
        subido_por=control,
        subido_en=timezone.now(),
    )
    catalogo.asignar_planos(banqueta, [plano])
    catalogo.asignar_planos(rampa, [plano])
    borrador = borradores.crear(control, del_valle)
    for concepto in (banqueta, guarnicion, rampa):
        borradores.a_mano(borrador, concepto, volumen=D("10"), renglones=[("Calle", D("10"))])
    for concepto in (banqueta, guarnicion):
        borradores.subir_fotos(borrador, concepto, [foto_suelta(borrador, archivos_en_memoria)])

    contenido = estimaciones.de(borrador)

    marcas = {c.concepto.clave: (c.sin_foto, c.sin_plano) for c in contenido.conceptos}
    assert marcas == {
        "9.1": (False, False),
        "9.2": (False, True),
        "9.3": (False, False),
        "9.4": (True, False),
    }
    assert [c.concepto.clave for c in contenido.faltan] == ["9.2", "9.4"]


def test_una_foto_subida_para_otro_contrato_no_sirve(obra, control, del_valle, archivos_en_memoria):
    banqueta = a_mano(del_valle, control)
    otro = contrato(obra, "INF-0002", quien=control)
    a_mano(otro, control)
    del_otro = borradores.crear(control, otro)
    borrador = borradores.crear(control, del_valle)

    with pytest.raises(borradores.EstimacionRechazada):
        borradores.subir_fotos(borrador, banqueta, [foto_suelta(del_otro, archivos_en_memoria)])


# El concepto que se queda sin posiciones cuenta a mano: el avance ya no le propone fotos, y las que
# tenía elegidas se sueltan de una vez, sin esperar a emitir.


def _un_borrador_normal(control, del_valle, concepto, fotos):
    borrador = borradores.crear(control, del_valle)
    borradores.elegir_fotos(borrador, concepto, fotos)
    return borrador


def _el_precargado_al_cancelar(control, del_valle, concepto, fotos):
    emitida = emitir(_un_borrador_normal(control, del_valle, concepto, fotos))
    return emision.cancelar(control, emitida, "Revisar el muro")


def _desligandolas(concepto, posiciones):
    for posicion in posiciones:
        catalogo.desligar(concepto, posicion.clave)


def _sin_marcar_ninguna(concepto, posiciones):
    catalogo.elegir_posiciones(concepto, [])


def _a_mano(borrador, concepto):
    borradores.a_mano(borrador, concepto, volumen=D("120"), renglones=[("Calle Pino", D("120"))])


def _legible(obra, control, lote, posicion, doble):
    return con_foto(obra, control, lote, posicion, doble, contenido=png(80, 60))


def _aparte(borrador, concepto):
    """Una foto subida aparte, con una imagen real: el PDF definitivo la lee."""
    return FotoDeLaEstimacion.objects.create(
        estimacion=borrador,
        concepto=concepto,
        clave=archivos.guardar("fotos/", png(80, 60), "image/png"),
    )


def _guardadas(estimacion, concepto) -> list[str]:
    return [
        f.clave for f in FotoDeLaEstimacion.objects.filter(estimacion=estimacion, concepto=concepto)
    ]


def _imagenes_del_pdf(client, borrador) -> list[tuple[int, int]]:
    """El tamaño de cada imagen del PDF de borrador. Sin planos ni firmas, solo las fotos."""
    datos = client.get(reverse("cobro:pdf", args=[borrador.pk])).content
    return [tamano for hoja in tamanos_de_imagenes(datos) for tamano in hoja]


@pytest.mark.parametrize("sin_posiciones", [_desligandolas, _sin_marcar_ninguna])
@pytest.mark.parametrize("con_fotos", [_un_borrador_normal, _el_precargado_al_cancelar])
def test_sin_posiciones_el_borrador_suelta_sus_fotos_de_avance_y_queda_sin_foto(
    client, obra, control, del_valle, lotes, muros, archivos_en_memoria, con_fotos, sin_posiciones
):
    muro = ligado(del_valle, control, "edificio", [muros["Muro PB"]])
    fotos = [
        _legible(obra, control, lote, muros["Muro PB"], archivos_en_memoria) for lote in lotes[:2]
    ]
    borrador = con_fotos(control, del_valle, muro, fotos)
    assert [f.de_avance for f in en_la_estimacion(borrador, muro).fotos] == fotos

    sin_posiciones(muro, [muros["Muro PB"]])
    _a_mano(borrador, muro)
    client.force_login(control)

    html = client.get(reverse("cobro:borrador", args=[borrador.pk])).text
    fila = elemento(html, f"[data-concepto='{muro.pk}']")
    assert "Fotos: 0 elegidas" in fila
    assert ">sin foto<" in fila
    assert en_la_estimacion(borrador, muro).sin_foto
    # Solo se fue la elección: la foto sigue en su captura y su archivo en el bucket.
    assert FotoDeAvance.objects.filter(pk__in=[f.pk for f in fotos]).count() == 2
    assert all(f.clave in archivos_en_memoria.objetos for f in fotos)


@pytest.mark.parametrize("sin_posiciones", [_desligandolas, _sin_marcar_ninguna])
def test_sin_posiciones_se_quedan_la_foto_subida_aparte_y_las_de_otro_concepto(
    client, obra, control, del_valle, lotes, muros, archivos_en_memoria, sin_posiciones
):
    muro = ligado(del_valle, control, "edificio", [muros["Muro PB"]])
    otro = ligado(del_valle, control, "edificio", [muros["Muro N1"]], clave="4.2.2")
    suya = con_foto(obra, control, lotes[0], muros["Muro PB"], archivos_en_memoria)
    de_otro = con_foto(obra, control, lotes[0], muros["Muro N1"], archivos_en_memoria)
    borrador = _un_borrador_normal(control, del_valle, muro, [suya])
    borradores.elegir_fotos(borrador, otro, [de_otro])
    (subida,) = borradores.subir_fotos(borrador, muro, [foto_suelta(borrador, archivos_en_memoria)])

    sin_posiciones(muro, [muros["Muro PB"]])
    _a_mano(borrador, muro)
    client.force_login(control)

    html = client.get(reverse("cobro:borrador", args=[borrador.pk])).text
    fila = elemento(html, f"[data-concepto='{muro.pk}']")
    assert "Fotos: 1 elegida<" in fila
    assert ">sin foto<" not in fila
    assert [f.pk for f in en_la_estimacion(borrador, muro).fotos] == [subida.pk]
    assert [f.de_avance for f in en_la_estimacion(borrador, otro).fotos] == [de_otro]


@pytest.mark.parametrize(
    "quita_una",
    [
        lambda concepto, pb, n1: catalogo.desligar(concepto, pb.clave),
        lambda concepto, pb, n1: catalogo.elegir_posiciones(concepto, [n1.clave]),
    ],
    ids=["desligar", "elegir_posiciones"],
)
def test_desligar_una_de_dos_posiciones_le_quita_su_foto_y_deja_la_de_la_otra(
    client, obra, control, del_valle, lotes, muros, archivos_en_memoria, quita_una
):
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    muro = ligado(del_valle, control, "edificio", [pb, n1])
    de_pb = con_foto(obra, control, lotes[0], pb, archivos_en_memoria, contenido=png(80, 60))
    de_n1 = con_foto(obra, control, lotes[0], n1, archivos_en_memoria, contenido=png(90, 70))
    borrador = _un_borrador_normal(control, del_valle, muro, [de_pb, de_n1])

    quita_una(muro, pb, n1)

    assert [p.nombre for p in catalogo.ligadas(muro)] == ["Muro N1"]
    client.force_login(control)
    html = client.get(reverse("cobro:borrador", args=[borrador.pk])).text
    assert "Fotos: 1 elegida<" in elemento(html, f"[data-concepto='{muro.pk}']")
    html = client.get(reverse("cobro:estimacion", args=[borrador.pk])).text
    reporte = elemento(html, "[data-reporte-fotografico]")
    assert de_n1.clave in reporte
    assert de_pb.clave not in reporte
    assert _imagenes_del_pdf(client, borrador) == [(90, 70)]
    # La fila sigue en el borrador: se borra al emitir.
    assert _guardadas(borrador, muro) == [de_pb.clave, de_n1.clave]
    assert _guardadas(emitir(borrador), muro) == [de_n1.clave]


@pytest.mark.parametrize("sin_posiciones", [_desligandolas, _sin_marcar_ninguna])
def test_al_concepto_de_la_emitida_no_se_le_quitan_las_posiciones_y_ella_conserva_sus_fotos(
    obra, control, del_valle, lotes, muros, archivos_en_memoria, sin_posiciones
):
    muro = ligado(del_valle, control, "edificio", [muros["Muro PB"]])
    foto = _legible(obra, control, lotes[0], muros["Muro PB"], archivos_en_memoria)
    emitida = emitir(_un_borrador_normal(control, del_valle, muro, [foto]))

    with pytest.raises(catalogo.CatalogoRechazado, match="cancela desde la última"):
        sin_posiciones(muro, [muros["Muro PB"]])

    assert [p.nombre for p in catalogo.ligadas(muro)] == ["Muro PB"]
    assert [f.de_avance for f in en_la_estimacion(emitida, muro).fotos] == [foto]


@pytest.mark.parametrize("sin_posiciones", [_desligandolas, _sin_marcar_ninguna])
def test_la_cancelada_conserva_sus_fotos_de_avance_y_su_precargado_las_suelta(
    obra, control, del_valle, lotes, muros, archivos_en_memoria, sin_posiciones
):
    muro = ligado(del_valle, control, "edificio", [muros["Muro PB"]])
    foto = _legible(obra, control, lotes[0], muros["Muro PB"], archivos_en_memoria)
    nuevo = _el_precargado_al_cancelar(control, del_valle, muro, [foto])

    sin_posiciones(muro, [muros["Muro PB"]])

    assert [f.de_avance for f in en_la_estimacion(nuevo.reemplaza_a, muro).fotos] == [foto]
    assert en_la_estimacion(nuevo, muro).fotos == []


# La foto de avance copiada de la cancelada cuya unidad ya no se propone: la pantalla de fotos no la
# muestra ni deja quitarla, y saldría en un PDF que ya no se retoca (ADR 0007). Lo que cambia la
# propuesta llega después de la copia, que se hace al cancelar.


def test_la_foto_del_lote_que_salio_no_se_reemite_y_la_del_lote_que_sigue_si(
    client, obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    pb = muros["Muro PB"]
    muro = ligado(del_valle, control, "nivel", [pb])
    sigue, sale = (_legible(obra, control, lote, pb, archivos_en_memoria) for lote in lotes[:2])
    borrador = _un_borrador_normal(control, del_valle, muro, [sigue, sale])
    aparte = _aparte(borrador, muro)
    nuevo = emision.cancelar(control, emitir(borrador), "Revisar el muro")

    contratos.quitar_lote(del_valle, lotes[1])

    assert [f.clave for f in estimaciones.fotos_propuestas(nuevo, muro)] == [sigue.clave]
    assert [f.clave for f in en_la_estimacion(nuevo, muro).fotos] == [sigue.clave, aparte.clave]
    client.force_login(control)
    html = client.get(reverse("cobro:borrador", args=[nuevo.pk])).text
    assert "Fotos: 2 elegidas" in elemento(html, f"[data-concepto='{muro.pk}']")

    reemitida = emitir(nuevo)

    assert _guardadas(reemitida, muro) == [sigue.clave, aparte.clave]
    # La cancelada conserva las que salieron en su PDF.
    assert _guardadas(nuevo.reemplaza_a, muro) == [sigue.clave, sale.clave, aparte.clave]


def test_la_foto_de_la_unidad_que_deja_de_contar_al_cambiar_la_unidad_de_conteo_no_se_reemite(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    muro = ligado(del_valle, control, "nivel", [pb, n1])
    # Por edificio el 1 ya no cuenta: su N1 sigue pendiente. El 2 sí, con sus dos niveles.
    deja_de_contar = _legible(obra, control, lotes[0], pb, archivos_en_memoria)
    siguen = [_legible(obra, control, lotes[1], p, archivos_en_memoria) for p in (pb, n1)]
    nuevo = _el_precargado_al_cancelar(control, del_valle, muro, [deja_de_contar, *siguen])

    catalogo.cambiar(control, muro, unidad_de_conteo="edificio")

    assert [u.lote for u in en_la_estimacion(nuevo, muro).unidades] == [lotes[1]]
    assert _guardadas(emitir(nuevo), muro) == [f.clave for f in siguen]


@pytest.mark.parametrize(
    "religar",
    [
        lambda concepto, sale, entra, sigue: catalogo.elegir_posiciones(
            concepto, [sigue.clave, entra.clave]
        ),
        lambda concepto, sale, entra, sigue: (
            catalogo.desligar(concepto, sale.clave),
            catalogo.ligar(concepto, [entra.clave]),
        ),
    ],
    ids=["elegir_posiciones", "desligar_y_ligar"],
)
def test_la_foto_de_la_posicion_que_se_cambio_al_religar_no_se_reemite(
    obra, control, del_valle, lotes, muros, archivos_en_memoria, religar
):
    pb, n1, n2 = muros["Muro PB"], muros["Muro N1"], muros["Muro N2"]
    muro = ligado(del_valle, control, "nivel", [pb, n1])
    de_pb, de_n1 = (_legible(obra, control, lotes[0], p, archivos_en_memoria) for p in (pb, n1))
    nuevo = _el_precargado_al_cancelar(control, del_valle, muro, [de_pb, de_n1])

    religar(muro, pb, n2, n1)

    assert [u.texto for u in en_la_estimacion(nuevo, muro).unidades] == ["N1"]
    assert _guardadas(emitir(nuevo), muro) == [de_n1.clave]


def test_si_su_unica_foto_era_del_lote_que_salio_queda_sin_foto_y_no_se_emite(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    pb = muros["Muro PB"]
    muro = ligado(del_valle, control, "nivel", [pb])
    _legible(obra, control, lotes[0], pb, archivos_en_memoria)
    sale = _legible(obra, control, lotes[1], pb, archivos_en_memoria)
    nuevo = _el_precargado_al_cancelar(control, del_valle, muro, [sale])

    contratos.quitar_lote(del_valle, lotes[1])

    assert en_la_estimacion(nuevo, muro).sin_foto
    with pytest.raises(emision.EstimacionRechazada, match=r"«4\.2\.1» no tiene foto"):
        emision.emitir(control, nuevo)


def test_la_foto_compartida_con_el_lote_que_sigue_se_reemite(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    pb = muros["Muro PB"]
    muro = ligado(del_valle, control, "nivel", [pb])
    cargos = [p for p in pb.partidas if p.lote_id in {lotes[0].pk, lotes[1].pk}]
    creadas = capturas.capturar(
        control,
        obra,
        cargos,
        100,
        fotos=[foto_de_avance(archivos_en_memoria, obra, contenido=png(80, 60))],
        maistro=el_maistro(obra),
    )
    # La fila que se propone y se elige es la de la captura más reciente: la de ese lote sale.
    elegida = max((c.fotos.get() for c in creadas), key=lambda f: f.captura_id)
    nuevo = _el_precargado_al_cancelar(control, del_valle, muro, [elegida])

    contratos.quitar_lote(del_valle, elegida.captura.lote)

    assert _guardadas(emitir(nuevo), muro) == [elegida.clave]


# En cualquier borrador, no solo en el de una cancelada, la foto de avance que ya no corresponde a
# una unidad deja de contar. Su fila solo se borra al emitir: si vuelve a corresponder, vuelve.


def _hoy(time_machine, dia):
    time_machine.move_to(datetime.datetime(2026, 10, dia, 18, tzinfo=datetime.UTC), tick=False)


def _periodo_hasta(borrador, dia):
    borradores.cambiar(
        borrador,
        inicio=datetime.date(2026, 10, 1),
        fin=datetime.date(2026, 10, dia),
        viviendas=None,
    )
    borrador.refresh_from_db()


def _contadas(borrador, concepto) -> list[str]:
    return [f.clave for f in en_la_estimacion(borrador, concepto).fotos]


def _una_queda_y_otra_sale(obra, control, del_valle, lotes, muros, time_machine, doble):
    """Un concepto por nivel con una foto que queda (la del N1 del primer lote, capturada el 14) y
    una que sale de cada manera de `_SALE` (la del PB del segundo, capturada el 17). Hoy es el 20,
    y el borrador que se cree va del 16 al 31."""
    muro = ligado(del_valle, control, "nivel", [muros["Muro PB"], muros["Muro N1"]])
    _hoy(time_machine, 14)
    queda = _legible(obra, control, lotes[0], muros["Muro N1"], doble)
    _hoy(time_machine, 17)
    sale = _legible(obra, control, lotes[1], muros["Muro PB"], doble)
    _hoy(time_machine, 20)
    return muro, queda, sale


_SALE = {
    "desligar": lambda borrador, muro, pb, n1, lote: catalogo.desligar(muro, pb.clave),
    "elegir_posiciones": lambda borrador, muro, pb, n1, lote: catalogo.elegir_posiciones(
        muro, [n1.clave]
    ),
    "sacar_el_lote": lambda borrador, muro, pb, n1, lote: contratos.quitar_lote(
        muro.contrato, lote
    ),
    "excluir_la_unidad": lambda borrador, muro, pb, n1, lote: borradores.elegir_unidades(
        borrador, muro, excluidas=[(lote, "PB", "")]
    ),
    "acortar_el_periodo": lambda borrador, muro, pb, n1, lote: _periodo_hasta(borrador, 15),
}


def test_al_sacar_un_lote_la_emitida_guarda_solo_la_foto_del_lote_que_sigue(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    pb = muros["Muro PB"]
    muro = ligado(del_valle, control, "nivel", [pb])
    sigue, sale = (_legible(obra, control, lote, pb, archivos_en_memoria) for lote in lotes[:2])
    borrador = _un_borrador_normal(control, del_valle, muro, [sigue, sale])

    contratos.quitar_lote(del_valle, lotes[1])

    assert _contadas(borrador, muro) == [sigue.clave]
    assert _guardadas(emitir(borrador), muro) == [sigue.clave]


def test_la_foto_de_una_unidad_excluida_no_cuenta_y_vuelve_al_incluirla(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    muro = ligado(del_valle, control, "nivel", [pb, n1])
    de_pb, de_n1 = (_legible(obra, control, lotes[0], p, archivos_en_memoria) for p in (pb, n1))
    borrador = _un_borrador_normal(control, del_valle, muro, [de_pb, de_n1])

    borradores.elegir_unidades(borrador, muro, excluidas=[(lotes[0], "PB", "")])
    assert _contadas(borrador, muro) == [de_n1.clave]

    borradores.elegir_unidades(borrador, muro, incluidas=[(lotes[0], "PB", "")])
    assert _contadas(borrador, muro) == [de_pb.clave, de_n1.clave]


def test_emitir_con_la_unidad_excluida_borra_su_foto(
    obra, control, del_valle, lotes, muros, archivos_en_memoria
):
    pb, n1 = muros["Muro PB"], muros["Muro N1"]
    muro = ligado(del_valle, control, "nivel", [pb, n1])
    de_pb, de_n1 = (_legible(obra, control, lotes[0], p, archivos_en_memoria) for p in (pb, n1))
    borrador = _un_borrador_normal(control, del_valle, muro, [de_pb, de_n1])
    borradores.elegir_unidades(borrador, muro, excluidas=[(lotes[0], "PB", "")])

    assert _guardadas(emitir(borrador), muro) == [de_n1.clave]


def test_la_foto_capturada_despues_del_fin_deja_de_contar_al_acortarlo_y_vuelve_al_alargarlo(
    obra, control, del_valle, lotes, muros, time_machine, archivos_en_memoria
):
    pb = muros["Muro PB"]
    muro = ligado(del_valle, control, "edificio", [pb])
    _hoy(time_machine, 14)
    antes = _legible(obra, control, lotes[0], pb, archivos_en_memoria)
    _hoy(time_machine, 17)  # La unidad baja y vuelve a terminarse: al 15 ya estaba terminada.
    con_foto(obra, control, lotes[0], pb, archivos_en_memoria, 75)
    despues = _legible(obra, control, lotes[0], pb, archivos_en_memoria)
    _hoy(time_machine, 20)
    borrador = _un_borrador_normal(control, del_valle, muro, [antes, despues])
    assert _contadas(borrador, muro) == [antes.clave, despues.clave]

    _periodo_hasta(borrador, 15)
    assert [u.lote for u in en_la_estimacion(borrador, muro).unidades] == [lotes[0]]
    assert _contadas(borrador, muro) == [antes.clave]

    _periodo_hasta(borrador, 31)
    assert _contadas(borrador, muro) == [antes.clave, despues.clave]


@pytest.mark.parametrize("sale_la_foto", _SALE.values(), ids=_SALE)
def test_la_foto_subida_aparte_se_queda_y_la_emitida_no_lleva_la_que_salio(
    obra, control, del_valle, lotes, muros, time_machine, archivos_en_memoria, sale_la_foto
):
    muro, queda, sale = _una_queda_y_otra_sale(
        obra, control, del_valle, lotes, muros, time_machine, archivos_en_memoria
    )
    borrador = _un_borrador_normal(control, del_valle, muro, [queda, sale])
    aparte = _aparte(borrador, muro)
    assert _contadas(borrador, muro) == [queda.clave, sale.clave, aparte.clave]

    sale_la_foto(borrador, muro, muros["Muro PB"], muros["Muro N1"], lotes[1])

    assert _contadas(borrador, muro) == [queda.clave, aparte.clave]
    assert _guardadas(emitir(borrador), muro) == [queda.clave, aparte.clave]


@pytest.mark.parametrize("sale_la_foto", _SALE.values(), ids=_SALE)
def test_si_la_que_salio_era_su_unica_foto_dice_sin_foto_y_no_se_emite_hasta_elegir_otra(
    client, obra, control, del_valle, lotes, muros, time_machine, archivos_en_memoria, sale_la_foto
):
    muro, queda, sale = _una_queda_y_otra_sale(
        obra, control, del_valle, lotes, muros, time_machine, archivos_en_memoria
    )
    borrador = _un_borrador_normal(control, del_valle, muro, [sale])

    sale_la_foto(borrador, muro, muros["Muro PB"], muros["Muro N1"], lotes[1])

    client.force_login(control)
    html = client.get(reverse("cobro:borrador", args=[borrador.pk])).text
    fila = elemento(html, f"[data-concepto='{muro.pk}']")
    assert "Fotos: 0 elegidas" in fila
    assert ">sin foto<" in fila
    firmantes_y_planos(borrador)
    with pytest.raises(emision.EstimacionRechazada, match=r"«4\.2\.1» no tiene foto\."):
        emision.emitir(control, borrador)

    borradores.elegir_fotos(borrador, muro, [queda])

    assert _guardadas(emision.emitir(control, borrador), muro) == [queda.clave]
