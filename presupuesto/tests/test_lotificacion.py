"""Nivel de lotificación: la propuesta sobre el árbol (del archivo o de la vigente) y los lotes
(ADR 0009)."""

from dataclasses import replace
from decimal import Decimal as D

import pytest

from cuentas.models import Cambio
from obras.tests.utiles import crear_administrador, crear_obra
from presupuesto import lotificacion, partidas, versiones, vigente
from presupuesto.publicacion import PublicacionRechazada, revisar, subir
from presupuesto.tests import opus_sintetico
from presupuesto.tests.arboles import SINTETICO, arbol
from presupuesto.tests.utiles import (
    archivo_sintetico,
    de_otro_archivo,
    de_un_tercer_archivo,
    edificio_4_en_lugar_del_3,
    publicar_arboleda,
    publicar_sintetico,
    renglon_de_opus,
    usos_dobles,
)
from presupuesto.versiones import Arbol

EDIFICIOS = ["Entrega de Edificio 1", "Entrega de Edificio 2", "Entrega de Edificio 3"]


def test_propone_el_nivel_en_el_que_los_hermanos_son_identicos():
    niveles = arbol(SINTETICO).niveles()

    assert [(n.nivel, n.agrupadores) for n in niveles] == [(0, 1), (1, 1), (2, 3), (3, 6)]
    edificios = niveles[2]
    assert edificios.ejemplos == [
        "Entrega de Edificio 1",
        "Entrega de Edificio 2",
        "Entrega de Edificio 3",
    ]
    assert (edificios.identicos, edificios.distintos) == (3, [])
    assert lotificacion.propuesta(niveles) == 2


def _con_muros_llamados(nombres: dict[int, str]):
    """El árbol sintético con otro nombre de «Muros» (por su ID) en algunos edificios."""
    esquema = SINTETICO
    for muros, nombre in nombres.items():
        esquema = esquema.replace(f"{muros} Muros", f"{muros} {nombre}")
    return arbol(esquema)


def test_propone_el_nivel_aunque_algun_lote_difiera_y_dice_cual():
    niveles = _con_muros_llamados({31: "Muros de carga"}).niveles()

    edificios = niveles[2]
    assert (edificios.identicos, edificios.distintos) == (2, ["Entrega de Edificio 3"])
    assert lotificacion.propuesta(niveles) == 2


def test_sin_hermanos_identicos_no_propone_nivel():
    niveles = _con_muros_llamados({21: "Muros de carga", 31: "Muros divisorios"}).niveles()

    assert [n.identicos for n in niveles] == [1, 1, 1, 1]
    assert lotificacion.propuesta(niveles) is None


def test_los_conceptos_distintos_hacen_distintos_a_sus_agrupadores():
    # La firma de un agrupador mira cada concepto que cuelga de él: su recurso, cantidad e importe.
    edificios = arbol(SINTETICO)
    muro_del_3 = edificios.nodo(32)
    otro = Arbol([replace(n, cantidad=D("41")) if n == muro_del_3 else n for n in edificios])

    assert otro.niveles()[2].distintos == ["Entrega de Edificio 3"]


@pytest.mark.django_db
def test_los_niveles_de_la_version_vigente_son_los_del_archivo_que_se_publico():
    obra = crear_obra()
    archivo = subir(crear_administrador(), obra, "arboleda.json.gz", archivo_sintetico())
    revision = revisar(archivo)

    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto

    assert versiones.arbol_de(presupuesto.vigente).niveles() == revision.niveles


def _con_muros(cambios: dict[int, dict], importe_total="53690.40") -> bytes:
    """El sintético con los muros de los edificios (renglones 12, 22 y 32) cambiados según
    `cambios` y dos recursos más sin matriz, 703 y 704, para un muro sin explosión."""
    renglones = opus_sintetico.renglones()
    for renglon in renglones:
        renglon.update(cambios.get(renglon["RenglonDePresupuestoId"], {}))
    muro = next(r for r in opus_sintetico.recursos() if r["RecursoId"] == 701)
    recursos = [
        *opus_sintetico.recursos(),
        {**muro, "RecursoId": 703, "Clave": "C-MURO-2"},
        {**muro, "RecursoId": 704, "Clave": "C-MURO-3"},
    ]
    proyecto = {**opus_sintetico.tablas().proyecto, "ImporteTotal": D(importe_total)}
    return archivo_sintetico(renglones=renglones, recursos=recursos, proyecto=proyecto)


_EN_CERO = {"Cantidad": D(0), "PrecioUnitario": D(0), "Total": D(0)}


@pytest.mark.django_db
@pytest.mark.parametrize(
    "contenido",
    [
        # Opus guarda 6 decimales; un archivo con más se redondea al publicarlo.
        pytest.param(
            lambda: _con_muros({32: {"Cantidad": D("40.0000001")}}), id="mas-de-6-decimales"
        ),
        # Dos conceptos (en cero, para que la explosión cuadre) cuyo recurso no tiene matriz:
        # solo el recurso distingue al Edificio 2 del 3. Si la base lo perdiera, saldrían
        # idénticos en su árbol y no en el del archivo.
        pytest.param(
            lambda: _con_muros(
                {
                    12: {"RecursoConceptoId": 703, **_EN_CERO},
                    32: {"RecursoConceptoId": 704, **_EN_CERO},
                },
                "44618.40",
            ),
            id="recurso-sin-explosion",
        ),
    ],
)
def test_el_arbol_de_la_base_y_el_del_archivo_dan_los_mismos_niveles(contenido):
    obra = crear_obra()
    archivo = subir(crear_administrador(), obra, "arboleda.json.gz", contenido())
    revision = revisar(archivo)

    presupuesto = publicar_sintetico(obra, contenido(), nivel_de_lotificacion=2).presupuesto

    assert versiones.arbol_de(presupuesto.vigente).niveles() == revision.niveles


@pytest.mark.django_db
def test_la_revision_de_la_version_base_propone_el_nivel():
    obra = crear_obra()
    archivo = subir(crear_administrador(), obra, "arboleda.json.gz", archivo_sintetico())

    revision = revisar(archivo)

    assert [n.nivel for n in revision.niveles] == [0, 1, 2, 3]
    assert revision.nivel_propuesto == 2


@pytest.mark.django_db
def test_cada_agrupador_del_nivel_elegido_es_un_lote_con_el_nombre_de_opus():
    obra = crear_obra()

    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto

    assert presupuesto.nivel_de_lotificacion == 2
    lotes = vigente.lotes(presupuesto)
    assert [lote.nombre for lote in lotes] == EDIFICIOS
    assert [lote.renglon.opus_id for lote in lotes] == [20, 10, 30]


@pytest.mark.django_db
def test_sin_nivel_de_lotificacion_el_presupuesto_no_tiene_lotes():
    obra = crear_obra()

    presupuesto = publicar_sintetico(obra).presupuesto

    assert presupuesto.nivel_de_lotificacion is None
    assert vigente.lotes(presupuesto) == []


@pytest.mark.django_db
def test_las_versiones_siguientes_heredan_los_lotes_y_el_que_desaparece_queda_retirado():
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    edificio_1 = vigente.lotes(presupuesto)[0]

    publicar_sintetico(obra, edificio_4_en_lugar_del_3())

    lotes = vigente.lotes(presupuesto)
    assert [lote.nombre for lote in lotes] == [*EDIFICIOS[:2], "Entrega de Edificio 4"]
    assert lotes[0] == edificio_1
    assert [lote.nombre for lote in vigente.lotes_retirados(presupuesto)] == [EDIFICIOS[2]]


@pytest.mark.django_db
def test_no_se_publica_con_un_nivel_sin_agrupadores_ni_se_elige_nivel_en_otra_version():
    obra = crear_obra()
    with pytest.raises(PublicacionRechazada, match="no tiene agrupadores en el nivel 4"):
        publicar_sintetico(obra, nivel_de_lotificacion=4)
    presupuesto = publicar_sintetico(obra).presupuesto

    with pytest.raises(PublicacionRechazada, match="solo se elige al publicar la versión base"):
        publicar_sintetico(obra, nivel_de_lotificacion=2)

    assert vigente.lotes(presupuesto) == []


@pytest.mark.django_db
def test_sin_requisiciones_el_nivel_se_cambia_y_los_lotes_se_rehacen(lotes_requisitados):
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto

    lotificacion.cambiar_nivel(crear_administrador(), presupuesto, 3)

    presupuesto.refresh_from_db()
    assert presupuesto.nivel_de_lotificacion == 3
    assert [lote.nombre for lote in vigente.lotes(presupuesto)] == ["Cimentación", "Muros"] * 3
    # Los edificios del nivel 2 ya no son lotes: no quedan como retirados.
    assert list(vigente.lotes_retirados(presupuesto)) == []
    assert Cambio.objects.filter(descripcion__contains="nivel de lotificación").count() == 1

    lotificacion.cambiar_nivel(crear_administrador("otro"), presupuesto, None)

    presupuesto.refresh_from_db()
    assert presupuesto.nivel_de_lotificacion is None
    assert vigente.lotes(presupuesto) == []
    assert list(vigente.lotes_retirados(presupuesto)) == []


@pytest.mark.django_db
def test_cambiar_el_nivel_se_rechaza_si_algun_lote_tiene_requisiciones(lotes_requisitados):
    obra = crear_obra()
    presupuesto = publicar_sintetico(obra, nivel_de_lotificacion=2).presupuesto
    publicar_sintetico(obra, edificio_4_en_lugar_del_3())
    lotes_requisitados.add(vigente.lotes_retirados(presupuesto).get().pk)

    with pytest.raises(lotificacion.CambioDeNivelRechazado, match="Entrega de Edificio 3"):
        lotificacion.cambiar_nivel(crear_administrador(), presupuesto, 3)

    presupuesto.refresh_from_db()
    assert presupuesto.nivel_de_lotificacion == 2
    assert len(vigente.lotes(presupuesto)) == 3


@pytest.mark.django_db
def test_con_3_partidas_de_control_el_rechazo_las_cuenta_y_el_nivel_no_cambia(lotes_requisitados):
    presupuesto = publicar_arboleda(crear_obra(), partidas_en=[21])

    with pytest.raises(lotificacion.CambioDeNivelRechazado) as rechazo:
        lotificacion.cambiar_nivel(crear_administrador(), presupuesto, 3)

    assert str(rechazo.value) == (
        "No se puede cambiar el nivel de lotificación de «Arboleda»: tiene 3 partidas de "
        "control. Control de obra tiene que quitarlas antes."
    )
    presupuesto.refresh_from_db()
    assert presupuesto.nivel_de_lotificacion == 2
    assert len(vigente.lotes(presupuesto)) == 3


@pytest.mark.django_db
def test_con_1_partida_de_control_el_rechazo_dice_partida_en_singular(lotes_requisitados):
    presupuesto = publicar_arboleda(crear_obra(), nivel=None, partidas_en=[21])

    with pytest.raises(lotificacion.CambioDeNivelRechazado) as rechazo:
        lotificacion.cambiar_nivel(crear_administrador(), presupuesto, 2)

    assert "tiene 1 partida de control. Control de obra" in str(rechazo.value)
    presupuesto.refresh_from_db()
    assert presupuesto.nivel_de_lotificacion is None


@pytest.mark.django_db
def test_con_partidas_y_requisiciones_el_rechazo_es_el_de_las_partidas(lotes_requisitados):
    presupuesto = publicar_arboleda(crear_obra(), partidas_en=[21])
    lotes_requisitados.add(vigente.lotes(presupuesto)[0].pk)

    causas = lotificacion.por_que_no_se_cambia(presupuesto)
    with pytest.raises(lotificacion.CambioDeNivelRechazado) as rechazo:
        lotificacion.cambiar_nivel(crear_administrador(), presupuesto, 3)

    assert causas.partidas_de_control == 3
    assert [lote.nombre for lote in causas.lotes_cargados] == ["Entrega de Edificio 1"]
    assert str(rechazo.value) == (
        "No se puede cambiar el nivel de lotificación de «Arboleda»: tiene 3 partidas de "
        "control. Control de obra tiene que quitarlas antes."
    )


@pytest.mark.django_db
def test_solo_con_requisiciones_el_rechazo_nombra_el_lote(lotes_requisitados):
    presupuesto = publicar_arboleda(crear_obra())
    lotes_requisitados.add(vigente.lotes(presupuesto)[0].pk)

    with pytest.raises(lotificacion.CambioDeNivelRechazado) as rechazo:
        lotificacion.cambiar_nivel(crear_administrador(), presupuesto, 3)

    assert str(rechazo.value) == (
        "No se puede cambiar el nivel de lotificación de «Arboleda»: "
        "«Entrega de Edificio 1» tiene requisiciones."
    )


@pytest.mark.django_db
def test_sin_partidas_ni_requisiciones_no_hay_causas_y_con_ellas_si(lotes_requisitados):
    presupuesto = publicar_sintetico(crear_obra(), nivel_de_lotificacion=2).presupuesto

    sin_nada = lotificacion.por_que_no_se_cambia(presupuesto)
    lotes_requisitados.add(vigente.lotes(presupuesto)[1].pk)
    con_requisiciones = lotificacion.por_que_no_se_cambia(presupuesto)

    assert not sin_nada.impiden
    assert sin_nada.partidas_de_control == 0 and sin_nada.lotes_cargados == {}
    assert sin_nada.renglones == []
    assert con_requisiciones.impiden
    assert con_requisiciones.renglones == ["«Entrega de Edificio 2» tiene requisiciones"]


@pytest.mark.django_db
def test_las_partidas_de_control_de_otro_presupuesto_ni_se_cuentan_ni_impiden(lotes_requisitados):
    """Tres presupuestos en la misma obra: «Arboleda» con 3 partidas de control, «Urbanización»
    con 1 y «Alameda» sin ninguna. Cada uno cuenta las suyas."""
    arboleda = publicar_arboleda(crear_obra(), partidas_en=[21])
    urbanizacion = publicar_sintetico(
        arboleda.obra, de_otro_archivo(), nombre="Urbanización"
    ).presupuesto
    partidas.elegir(crear_administrador("otro"), urbanizacion, [renglon_de_opus(urbanizacion, 21)])
    alameda = publicar_sintetico(
        arboleda.obra, de_un_tercer_archivo("Alameda"), nivel_de_lotificacion=2
    ).presupuesto
    admin = crear_administrador()

    causas = [lotificacion.por_que_no_se_cambia(p) for p in (arboleda, urbanizacion, alameda)]
    lotificacion.cambiar_nivel(admin, alameda, 3)

    assert [c.partidas_de_control for c in causas] == [3, 1, 0]
    assert not causas[2].impiden
    alameda.refresh_from_db()
    assert alameda.nivel_de_lotificacion == 3
    # Control: el que sí tiene partidas sigue sin poder cambiarlo, y dice las suyas.
    with pytest.raises(lotificacion.CambioDeNivelRechazado, match="tiene 3 partidas de control"):
        lotificacion.cambiar_nivel(admin, arboleda, 3)


@pytest.mark.django_db
def test_las_requisiciones_en_un_lote_de_otro_presupuesto_no_son_causa_de_este(lotes_requisitados):
    obra = crear_obra()
    arboleda = publicar_arboleda(obra)
    alameda = publicar_sintetico(
        obra, de_otro_archivo(), nivel_de_lotificacion=2, nombre="Alameda"
    ).presupuesto
    lotes_requisitados.add(vigente.lotes(alameda)[1].pk)

    de_arboleda = lotificacion.por_que_no_se_cambia(arboleda)
    de_alameda = lotificacion.por_que_no_se_cambia(alameda)
    lotificacion.cambiar_nivel(crear_administrador(), arboleda, 3)

    assert lotificacion.usos(arboleda) == {}
    assert not de_arboleda.impiden
    arboleda.refresh_from_db()
    assert arboleda.nivel_de_lotificacion == 3
    # Control: en su presupuesto, ese lote sí es causa.
    assert de_alameda.renglones == ["«Entrega de Edificio 2» tiene requisiciones"]
    assert list(de_alameda.lotes_cargados) == [vigente.lotes(alameda)[1]]


@pytest.mark.django_db
def test_con_requisiciones_en_dos_lotes_las_causas_y_el_rechazo_nombran_los_dos(lotes_requisitados):
    presupuesto = publicar_arboleda(crear_obra())
    lotes = vigente.lotes(presupuesto)
    lotes_requisitados.update({lotes[2].pk, lotes[0].pk})

    causas = lotificacion.por_que_no_se_cambia(presupuesto)
    with pytest.raises(lotificacion.CambioDeNivelRechazado) as rechazo:
        lotificacion.cambiar_nivel(crear_administrador(), presupuesto, 3)

    assert causas.renglones == [
        "«Entrega de Edificio 1» tiene requisiciones",
        "«Entrega de Edificio 3» tiene requisiciones",
    ]
    assert str(rechazo.value) == (
        "No se puede cambiar el nivel de lotificación de «Arboleda»: "
        "«Entrega de Edificio 1» tiene requisiciones; «Entrega de Edificio 3» tiene requisiciones."
    )


@pytest.mark.django_db
def test_el_lote_con_dos_cosas_cargadas_las_dice_juntas_con_y():
    presupuesto = publicar_arboleda(crear_obra())
    lotes = vigente.lotes(presupuesto)

    with usos_dobles("lotes", "requisiciones", "avance") as cargados:
        cargados["requisiciones"].update({lotes[0].pk, lotes[2].pk})
        cargados["avance"].add(lotes[0].pk)
        causas = lotificacion.por_que_no_se_cambia(presupuesto)
        with pytest.raises(lotificacion.CambioDeNivelRechazado) as rechazo:
            lotificacion.cambiar_nivel(crear_administrador(), presupuesto, 3)

    assert causas.renglones == [
        "«Entrega de Edificio 1» tiene avance y requisiciones",
        "«Entrega de Edificio 3» tiene requisiciones",
    ]
    assert str(rechazo.value) == (
        "No se puede cambiar el nivel de lotificación de «Arboleda»: «Entrega de Edificio 1» "
        "tiene avance y requisiciones; «Entrega de Edificio 3» tiene requisiciones."
    )
