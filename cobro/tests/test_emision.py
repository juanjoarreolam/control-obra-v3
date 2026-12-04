"""Emitir y cancelar la estimación al cliente (#206). Emitir congela lo que el borrador
calculaba y guarda el PDF definitivo (con firmas, sin marca de agua) una sola vez; cancelar
deja estimables sus unidades y crea el borrador con el mismo número, precargado. Todo con datos
inventados."""

import datetime
from decimal import Decimal as D

import pytest

import archivos
from cobro import borradores, caratula, catalogo, contratos, emision, estimaciones
from cobro.models import (
    Firmante,
    FotoDeLaEstimacion,
    Papel,
    PlanoDeConjunto,
    UnidadEstimada,
)
from cobro.tests.imagenes import foto, paginas, png, tamanos_de_imagenes
from cobro.tests.utiles import a_mano, capturar, ligado

pytestmark = pytest.mark.django_db

FIRMAS = {Papel.REALIZO: (123, 45), Papel.AUTORIZO: (131, 47)}  # ninguna otra imagen mide eso


@pytest.fixture
def firmado(del_valle):
    for papel, nombre in [(Papel.REALIZO, "Ana Torres Ruiz"), (Papel.AUTORIZO, "Luis Pérez")]:
        Firmante.objects.create(
            contrato=del_valle,
            papel=papel,
            nombre=nombre,
            cargo="Firma",
            firma=archivos.guardar("firmas/", png(*FIRMAS[papel], transparente=True), "image/png"),
        )
    return del_valle


def _plano(contrato, control, nombre="Conjunto etapa 1"):
    return PlanoDeConjunto.objects.create(
        contrato=contrato,
        nombre=nombre,
        archivo=archivos.guardar("planos/", png(300, 200), "image/png"),
        subido_por=control,
        subido_en=datetime.datetime(2026, 10, 1, tzinfo=datetime.UTC),
    )


def _foto(estimacion, concepto, semilla=0):
    return FotoDeLaEstimacion.objects.create(
        estimacion=estimacion,
        concepto=concepto,
        clave=archivos.guardar("fotos/", foto(semilla), "image/jpeg"),
    )


@pytest.fixture
def conceptos(obra, control, firmado, lotes, muros, archivos_en_memoria):
    """El Muro PB por edificio (terminado en los edificios 1 y 2) y la banqueta a mano, los dos
    con su plano."""
    muro = ligado(firmado, control, "edificio", [muros["Muro PB"]], clave="VIV-4.2.1")
    banqueta = a_mano(firmado, control, clave="URB-9.1")
    plano = _plano(firmado, control)
    muro.planos.add(plano)
    banqueta.planos.add(plano)
    for lote in lotes[:2]:
        capturar(archivos_en_memoria, obra, control, lote, [muros["Muro PB"]])
    return muro, banqueta


@pytest.fixture
def borrador(control, firmado, conceptos):
    muro, banqueta = conceptos
    elegido = borradores.crear(control, firmado)
    borradores.a_mano(elegido, banqueta, volumen=D("12.5"), renglones=[("Calle Pino", D("12.5"))])
    _foto(elegido, muro)
    _foto(elegido, banqueta, 1)
    return elegido


# Requisitos.


def test_emitir_un_concepto_sin_foto_se_rechaza_nombrandolo(control, borrador, conceptos):
    _, banqueta = conceptos
    FotoDeLaEstimacion.objects.filter(estimacion=borrador, concepto=banqueta).delete()

    with pytest.raises(borradores.EstimacionRechazada, match=r"«URB-9.1» no tiene foto"):
        emision.emitir(control, borrador)

    borrador.refresh_from_db()
    assert borrador.es_borrador


def test_emitir_un_concepto_sin_plano_se_rechaza_nombrandolo(control, borrador, conceptos):
    muro, _ = conceptos
    muro.planos.clear()

    with pytest.raises(borradores.EstimacionRechazada, match=r"«VIV-4.2.1» no tiene plano"):
        emision.emitir(control, borrador)


def test_sin_los_dos_firmantes_no_se_emite(control, borrador, firmado):
    Firmante.objects.filter(contrato=firmado, papel=Papel.AUTORIZO).delete()

    with pytest.raises(borradores.EstimacionRechazada, match="Autorizó"):
        emision.emitir(control, borrador)


def test_una_emitida_no_se_vuelve_a_emitir(control, borrador):
    emision.emitir(control, borrador)

    with pytest.raises(borradores.EstimacionRechazada, match="emitida"):
        emision.emitir(control, borrador)


# Emitir.


def test_emitir_guarda_el_pdf_definitivo_con_las_dos_firmas_y_sin_marca_de_agua(
    control, borrador, archivos_en_memoria, time_machine
):
    time_machine.move_to(datetime.datetime(2026, 10, 20, 18, tzinfo=datetime.UTC), tick=False)

    emitida = emision.emitir(control, borrador)

    assert emitida.estado == "emitida"
    assert (emitida.emitida_por, emitida.emitida_en.date()) == (
        control,
        datetime.date(2026, 10, 20),
    )
    guardado = archivos_en_memoria.objetos[emitida.pdf]
    assert guardado.startswith(b"%PDF")
    hojas = paginas(guardado)
    assert all("BORRADOR" not in hoja for hoja in hojas)
    for imagenes in tamanos_de_imagenes(guardado):
        assert set(FIRMAS.values()) <= set(imagenes)


def test_descargar_dos_veces_da_el_mismo_archivo_aunque_cambien_el_plano_y_la_firma(
    control, borrador, firmado, archivos_en_memoria
):
    emitida = emision.emitir(control, borrador)
    primera = emision.pdf_guardado(emitida)

    plano = firmado.planos.get()
    plano.archivo = archivos.guardar("planos/", png(400, 300, (200, 0, 0)), "image/png")
    plano.save()
    firmante = firmado.firmantes.get(papel=Papel.REALIZO)
    firmante.firma = archivos.guardar("firmas/", png(99, 33), "image/png")
    firmante.save()

    assert emision.pdf_guardado(emitida) == primera
    assert primera == archivos_en_memoria.objetos[emitida.pdf]


def test_emitir_congela_unidades_montos_a_mano_y_fotos(
    obra, control, borrador, conceptos, lotes, muros, archivos_en_memoria
):
    muro, _ = conceptos
    calculada = caratula.de(borrador).actual

    emitida = emision.emitir(control, borrador)

    assert emitida.importe == calculada.importe == D("2000") + D("12.5") * D("350")
    assert emitida.retencion_calculada == calculada.retencion.calculada
    estimadas = UnidadEstimada.objects.filter(estimacion=emitida)
    assert sorted(u.nombre_del_lote for u in estimadas) == sorted(lote.nombre for lote in lotes[:2])
    # Lo que pase después en el avance o el catálogo no cambia lo emitido.
    capturar(archivos_en_memoria, obra, control, lotes[2], [muros["Muro PB"]])
    muro.precio_alzado = D("5000")
    muro.save()
    contenido = estimaciones.de(emitida)
    (del_muro,) = [c for c in contenido.conceptos if c.concepto.pk == muro.pk]
    assert len(del_muro.unidades) == 2
    assert caratula.de(emitida).actual.importe == calculada.importe
    assert len(contenido.estimados) == 2 and all(c.fotos for c in contenido.estimados)


def test_un_convenio_de_catalogo_posterior_no_cambia_los_conceptos_de_la_emitida(
    control, borrador, conceptos, firmado
):
    muro, banqueta = conceptos
    emitida = emision.emitir(control, borrador)
    cm = contratos.agregar_convenio(
        control,
        firmado,
        numero="CM-01",
        fecha=datetime.date(2027, 3, 1),
        inicio=datetime.date(2026, 10, 1),
        fin=datetime.date(2027, 12, 31),
        monto=None,
        tipos=["catalogo"],
        descripcion="Ajuste del catálogo",
    )

    catalogo.cambiar(
        control, muro, convenio=cm, precio_alzado=D("5000"), cantidad=D("7"), descripcion="Otro"
    )
    catalogo.agregar(
        control,
        firmado,
        convenio=cm,
        clave="EXT-1",
        grupo="Extraordinarios",
        descripcion="Pozo",
        unidad="PZA",
        cantidad=D("1"),
        precio_alzado=D("9000"),
    )

    contenido = estimaciones.de(emitida)
    del_muro = next(c for c in contenido.conceptos if c.concepto.pk == muro.pk)
    assert (del_muro.concepto.precio_alzado, del_muro.concepto.cantidad) == (D("1000"), D("100"))
    assert del_muro.concepto.descripcion == "Muros"
    assert del_muro.importe == D("2000.00")
    assert contenido.importe == emitida.importe
    assert [c.concepto.clave for c in contenido.conceptos] == ["VIV-4.2.1", "URB-9.1"]
    # El borrador siguiente ya usa el catálogo de hoy.
    siguiente = estimaciones.de(borradores.crear(control, firmado))
    assert [c.concepto.precio_alzado for c in siguiente.conceptos] == [
        D("5000"),
        banqueta.precio_alzado,
        D("9000"),
    ]


def test_las_unidades_emitidas_ya_no_se_proponen_en_la_siguiente(
    obra, control, borrador, conceptos, lotes, muros, archivos_en_memoria
):
    muro, _ = conceptos
    emision.emitir(control, borrador)
    capturar(archivos_en_memoria, obra, control, lotes[2], [muros["Muro PB"]])

    siguiente = borradores.crear(control, borrador.contrato)

    (del_muro,) = [c for c in estimaciones.de(siguiente).conceptos if c.concepto.pk == muro.pk]
    assert [u.lote for u in del_muro.unidades] == [lotes[2]]
    assert del_muro.acumulado == 3


# Cancelar.


@pytest.fixture
def tres(obra, control, firmado, lotes, muros, archivos_en_memoria):
    """La 1 y la 2 emitidas con banqueta a mano; la 3 emitida con el Muro PB de los edificios 1
    y 2 y una deducción."""
    muro = ligado(firmado, control, "edificio", [muros["Muro PB"]], clave="VIV-4.2.1")
    banqueta = a_mano(firmado, control, clave="URB-9.1")
    plano = _plano(firmado, control)
    muro.planos.add(plano)
    banqueta.planos.add(plano)
    for volumen in (D("10"), D("20")):
        elegido = borradores.crear(control, firmado)
        borradores.a_mano(elegido, banqueta, volumen=volumen, renglones=[("Calle", volumen)])
        _foto(elegido, banqueta, int(volumen))
        emision.emitir(control, elegido)
    for lote in lotes[:2]:
        capturar(archivos_en_memoria, obra, control, lote, [muros["Muro PB"]])
    tercera = borradores.crear(control, firmado)
    _foto(tercera, muro, 3)
    borradores.agregar_renglon(tercera, "deduccion", texto="Limpieza", monto=D("750"))
    return muro, emision.emitir(control, tercera)


def _unidades(estimacion, concepto):
    (suyo,) = [c for c in estimaciones.de(estimacion).conceptos if c.concepto.pk == concepto.pk]
    return [u.lote for u in suyo.unidades]


def test_cancelar_la_2_estando_emitida_la_3_se_rechaza(control, firmado, tres):
    segunda = firmado.estimaciones.get(numero=2)

    assert not emision.cancelable(segunda)
    with pytest.raises(borradores.EstimacionRechazada, match="Estimación 3"):
        emision.cancelar(control, segunda, "Error en el periodo")

    segunda.refresh_from_db()
    assert segunda.es_emitida


def test_cancelar_pide_motivo(control, tres):
    _, tercera = tres

    with pytest.raises(borradores.EstimacionRechazada, match="motivo"):
        emision.cancelar(control, tercera, "  ")


def test_cancelar_la_3_la_marca_conserva_su_pdf_y_crea_el_borrador_3_precargado(
    control, firmado, tres, lotes, archivos_en_memoria
):
    muro, tercera = tres
    pdf_de_la_tercera = emision.pdf_guardado(tercera)

    nuevo = emision.cancelar(control, tercera, "El cliente pidió otro periodo")

    tercera.refresh_from_db()
    assert tercera.es_cancelada
    assert tercera.cancelada_por == control and tercera.cancelada_en is not None
    assert tercera.motivo_de_la_cancelacion == "El cliente pidió otro periodo"
    assert emision.pdf_guardado(tercera) == pdf_de_la_tercera
    assert (nuevo.numero, nuevo.estado, nuevo.inicio, nuevo.fin) == (
        3,
        "borrador",
        tercera.inicio,
        tercera.fin,
    )
    assert _unidades(nuevo, muro) == lotes[:2]
    assert [(r.tipo, r.texto, r.monto) for r in nuevo.renglones.all()] == [
        ("deduccion", "Limpieza", D("750.00"))
    ]
    assert [f.clave for f in nuevo.fotos.all()] == [f.clave for f in tercera.fotos.all()]


def test_el_borrador_precargado_trae_las_unidades_de_la_cancelada_aunque_una_haya_bajado(
    obra, control, tres, lotes, muros, archivos_en_memoria
):
    muro, tercera = tres
    capturar(archivos_en_memoria, obra, control, lotes[1], [muros["Muro PB"]], 75)

    nuevo = emision.cancelar(control, tercera, "Revisar el edificio 2")

    (del_muro,) = [c for c in estimaciones.de(nuevo).conceptos if c.concepto.pk == muro.pk]
    assert [u.lote for u in del_muro.unidades] == lotes[:2]
    assert [u.lote for u in del_muro.precargadas_sin_terminar] == [lotes[1]]
    borradores.elegir_unidades(nuevo, muro, excluidas=[(lotes[1], "", "")])
    assert _unidades(nuevo, muro) == [lotes[0]]
    emision.emitir(control, nuevo)
    assert [u.lote for u in UnidadEstimada.objects.filter(estimacion=nuevo)] == [lotes[0]]


def test_cancelar_borra_el_borrador_posterior_solo_si_se_confirma(control, firmado, tres):
    _, tercera = tres
    cuarta = borradores.crear(control, firmado)

    with pytest.raises(borradores.EstimacionRechazada, match="borrador"):
        emision.cancelar(control, tercera, "Error")
    assert firmado.estimaciones.filter(pk=cuarta.pk).exists()

    nuevo = emision.cancelar(control, tercera, "Error", borrar_borrador=True)

    assert not firmado.estimaciones.filter(pk=cuarta.pk).exists()
    assert borradores.de(firmado) == nuevo


def test_una_unidad_de_la_cancelada_excluida_al_reemitir_es_estimable_en_la_4(
    control, firmado, tres, lotes
):
    muro, tercera = tres
    reemision = emision.cancelar(control, tercera, "Faltó revisar el edificio 2")
    borradores.elegir_unidades(reemision, muro, excluidas=[(lotes[1], "", "")])
    assert _unidades(reemision, muro) == [lotes[0]]
    emision.emitir(control, reemision)

    cuarta = borradores.crear(control, firmado)

    assert cuarta.numero == 4
    assert _unidades(cuarta, muro) == [lotes[1]]
