"""Las reglas del árbol sobre el árbol en memoria, sin base de datos (fase 5 de la spec #79)."""

from decimal import Decimal as D

from presupuesto import versiones
from presupuesto.opus.archivo import leer
from presupuesto.opus.armado import armar
from presupuesto.tests import opus_sintetico, utiles
from presupuesto.tests.arboles import SINTETICO, arbol
from presupuesto.versiones import Arbol


def _ids(nodos):
    return [n.renglon_id for n in nodos]


def test_un_arbol_de_tres_niveles_se_arma_sin_base_de_datos():
    chico = arbol("""
        1 Obra
          2 Presupuesto
            3 Edificio
              - 4 Muro
              - 5 Firme
            6 Patio
    """)

    assert [(n.renglon_id, n.nivel, n.tipo) for n in chico] == [
        (1, -1, "raiz"),
        (2, 0, "agrupador"),
        (3, 1, "agrupador"),
        (4, 2, "concepto"),
        (5, 2, "concepto"),
        (6, 1, "agrupador"),
    ]
    assert _ids(chico.hijos(2)) == [3, 6]
    assert _ids(chico.ancestros(5)) == [1, 2, 3]
    assert _ids(chico.descendientes(3)) == [4, 5]
    assert _ids(chico.descendientes(2)) == [3, 4, 5, 6]
    assert len(arbol(SINTETICO)) == 18


# «Muros» del Edificio 1 (21) dentro de su «Cimentación» (23): `muros_dentro_de_la_cimentacion`.
MUROS_EN_LA_CIMENTACION = """
    1 Arboleda sintético
      2 Presupuesto
        3 Vivienda vertical
          20 Entrega de Edificio 1
            23 Cimentación
              - 24 Firme
              21 Muros
                - 22 Muro
          10 Entrega de Edificio 2
            13 Cimentación
              - 14 Firme
            11 Muros
              - 12 Muro
"""


def test_sin_anidar_ninguna_partida_tiene_contenedora():
    sintetico = arbol(SINTETICO)

    assert sintetico.anidadas([23, 21, 13, 11]) == {}
    assert sintetico.contenedora(22, [23, 21]).renglon_id == 21
    assert sintetico.contenedora(21, [23, 21]) is None
    assert _ids(sintetico.contenidas(20, [23, 21, 11])) == [23, 21]
    assert sintetico.contenidas(21, [23, 21]) == []


def test_una_partida_dentro_de_otra_tiene_por_contenedora_la_mas_cercana():
    movido = arbol(MUROS_EN_LA_CIMENTACION)

    assert movido.anidadas([21, 23, 11]) == {21: 23}
    # Con el edificio también elegido, cada una cuenta en la más cercana que la contiene.
    assert movido.anidadas([20, 21, 23]) == {23: 20, 21: 23}
    assert movido.contenedora(22, [20, 23]).renglon_id == 23
    assert _ids(movido.contenidas(20, [21, 23])) == [23, 21]


def test_en_un_tramo_del_arbol_la_contencion_solo_mira_lo_que_trae():
    """Lo que cuelga de unas partidas (sin sus ancestros), como lo lee `vigente` para la
    explosión de una sola partida."""
    completo = arbol(MUROS_EN_LA_CIMENTACION)
    tramo = Arbol([completo.nodo(23), *completo.descendientes(23)])

    assert _ids(tramo) == [23, 24, 21, 22]
    assert tramo.padre(23) is None and tramo.ancestros(22) == [tramo.nodo(23), tramo.nodo(21)]
    assert tramo.anidadas([20, 23, 21]) == {21: 23}
    assert tramo.contenedora(23, [20, 21]) is None


def test_lo_suelto_es_lo_que_no_es_partida_ni_cuelga_de_una():
    sintetico = arbol(SINTETICO)

    sueltos = sintetico.sueltos([20, 11])

    assert _ids(sueltos) == [1, 2, 3, 10, 13, 14, 30, 33, 34, 31, 32]


# «Entrega de Edificio 3» (30) metido en el Edificio 1, en el nivel 3, con lo suyo un nivel abajo:
# `edificio_3_dentro_del_1`.
EDIFICIO_3_DENTRO_DEL_1 = """
    1 Arboleda sintético
      2 Presupuesto
        3 Vivienda vertical
          20 Entrega de Edificio 1
            23 Cimentación
              - 24 Firme
            21 Muros
              - 22 Muro
            30 Entrega de Edificio 3
              33 Cimentación
                - 34 Firme
              31 Muros
                - 32 Muro
          10 Entrega de Edificio 2
            13 Cimentación
              - 14 Firme
            11 Muros
              - 12 Muro
"""


def test_los_lotes_son_los_agrupadores_del_nivel_de_lotificacion():
    sintetico = arbol(SINTETICO)

    assert _ids(sintetico.lotes(2)) == [20, 10, 30]
    assert _ids(sintetico.lotes(3)) == [23, 21, 13, 11, 33, 31]
    assert sintetico.lotes(4) == []  # solo conceptos
    assert sintetico.lotes(None) == []  # sin nivel de lotificación


def test_el_lote_de_un_nodo_es_el_agrupador_del_nivel_de_lotificacion_en_su_camino():
    sintetico = arbol(SINTETICO)

    assert sintetico.lote_de(22, 2).renglon_id == 20
    assert sintetico.lote_de(10, 2).renglon_id == 10
    assert sintetico.lote_de(22, 3).renglon_id == 21
    assert sintetico.lote_de(3, 2) is None  # arriba del nivel: agrupa varios lotes
    assert sintetico.lote_de(22, None) is None


def test_la_ruta_en_el_lote_va_de_debajo_del_lote_al_renglon():
    sintetico = arbol(SINTETICO)

    assert _ids(sintetico.ruta_en_el_lote(22, 20)) == [21, 22]
    assert _ids(sintetico.ruta_en_el_lote(21, 20)) == [21]
    assert _ids(sintetico.ruta_en_el_lote(20, 20)) == [20]  # el propio lote es toda su ruta
    assert _ids(sintetico.ruta_en_el_lote(21, None)) == [3, 20, 21]  # sin lotes: desde nivel 1
    assert sintetico.ruta_en_el_lote(11, 20) is None  # no está en ese lote


def test_los_lotes_nunca_quedan_uno_dentro_de_otro():
    """Un agrupador que sale del nivel de lotificación deja de ser lote (queda retirado) y lo
    suyo es del lote del nivel en su camino."""
    movido = arbol(EDIFICIO_3_DENTRO_DEL_1)

    lotes = movido.lotes(2)

    assert _ids(lotes) == [20, 10]
    assert movido.anidadas(lotes) == {}
    assert movido.lote_de(32, 2).renglon_id == 20
    assert movido.lote_de(30, 2).renglon_id == 20


def _forma(un_arbol):
    return [(n.renglon_id, n.padre_id, n.nivel, n.tipo) for n in un_arbol]


def test_el_archivo_de_opus_se_convierte_al_mismo_arbol_sin_base_de_datos():
    opus = armar(opus_sintetico.tablas())

    convertido = versiones.arbol_del_archivo(opus)

    assert _forma(convertido) == _forma(arbol(SINTETICO))
    muro = convertido.nodo(22)
    assert (muro.opus_id, muro.cantidad, muro.total) == (22, D("40"), D("4536.00"))
    assert convertido.nodo(20).descripcion == "Entrega de Edificio 1"


def test_al_convertir_el_archivo_cada_renglon_lleva_la_llave_de_su_renglon_publicado():
    """Las reglas cruzan el árbol con partidas y lotes por el id del `Renglon`; lo que el
    archivo trae nuevo (sin `Renglon`) lleva una llave que no casa con ninguno."""
    opus = armar(opus_sintetico.tablas())
    publicados = {r.id: 1000 + r.id for r in opus.renglones if r.id not in (30, 31, 32)}

    convertido = versiones.arbol_del_archivo(opus, publicados)

    assert convertido.nodo(1020).opus_id == 20
    assert convertido.padre(1021).renglon_id == 1020
    nuevos = [n for n in convertido if n.opus_id in (30, 31, 32)]
    assert [n.opus_id for n in nuevos] == [30, 31, 32]
    assert all(n.renglon_id < 0 for n in nuevos)
    assert convertido.padre(nuevos[1]).opus_id == 30
    assert _ids(convertido.lotes(2)) == [1020, 1010, nuevos[0].renglon_id]


# «Muros» del Edificio 1 (21) pasa al Edificio 2 (10), tras su «Muros»: `muros_del_edificio_1_al_2`.
MUROS_DEL_1_EN_EL_2 = """
    1 Arboleda sintético
      2 Presupuesto
        3 Vivienda vertical
          20 Entrega de Edificio 1
            23 Cimentación
              - 24 Firme
          10 Entrega de Edificio 2
            13 Cimentación
              - 14 Firme
            11 Muros
              - 12 Muro
            21 Muros
              - 22 Muro
"""


def test_una_partida_de_la_rama_modelo_cambia_de_lote_si_el_arbol_la_cuelga_de_otro():
    movido = arbol(MUROS_DEL_1_EN_EL_2)

    # La rama modelo es el Edificio 1; 99 ya no está en el árbol (queda retirada, no cuenta).
    assert _ids(movido.fuera_del_lote([23, 21, 99], 20, nivel=2)) == [21]
    assert movido.fuera_del_lote([23, 13], 20, nivel=2) == [movido.nodo(13)]
    assert movido.fuera_del_lote([21], None, nivel=None) == []  # sin lotes no hay rama modelo


def test_si_el_lote_de_la_rama_modelo_sale_de_su_nivel_sus_partidas_cambian_de_lote():
    movido = arbol(EDIFICIO_3_DENTRO_DEL_1)

    assert _ids(movido.fuera_del_lote([33, 31], 30, nivel=2)) == [33, 31]
    assert _ids(movido.fuera_del_lote([23, 21, 33], 20, nivel=2)) == []


# La cimentación de un edificio con sus contraligas (102, 104, 105 y 106) y la losa plana entre
# ellas; la versión nueva pasa la 104 a la losa, retira la 105 y vuelve agrupador la 106.
CIMENTACION_Y_LOSA = """
    1 Obra
      2 Presupuesto
        100 CIMENTACION EDIFICIO
          - 101 Excavación
          - 102 Contraliga CT-0 25x40
          - 103 Losa plana
          - 104 Contraliga CT-0 25x35
          - 105 Contraliga CT-2 25x35
          - 106 Contraliga CT-3 25x40
        200 LOSA N1
          - 201 Malla
"""
CONTRALIGAS_CAMBIADAS = """
    1 Obra
      2 Presupuesto
        100 CIMENTACION EDIFICIO
          - 101 Excavación
          - 102 Contraliga CT-0 25x40
          - 103 Losa plana
          106 Contraliga CT-3 25x40
        200 LOSA N1
          - 201 Malla
          - 104 Contraliga CT-0 25x35
"""


def test_un_concepto_sale_de_su_agrupador_si_cuelga_de_otro_o_deja_de_ser_concepto():
    """La regla de la partida de varios conceptos que una versión cambia (ADR 0020)."""
    contraligas = {102: 100, 104: 100, 105: 100, 106: 100}  # cada concepto, con su agrupador

    # La 104 cuelga de la losa y la 106 ya no es concepto, en el orden del árbol; la 105 no
    # está en él: retirada, sigue en su partida.
    assert _ids(arbol(CONTRALIGAS_CAMBIADAS).fuera_de_su_agrupador(contraligas)) == [106, 104]
    # Control: en su agrupador, ninguno sale.
    assert arbol(CIMENTACION_Y_LOSA).fuera_de_su_agrupador(contraligas) == []


def test_las_reglas_se_aplican_igual_al_arbol_del_archivo_en_revision():
    """Lo que avisa la revisión antes de publicar, sin base de datos (`arbol_del_archivo`)."""
    anidada = versiones.arbol_del_archivo(leer(utiles.muros_dentro_de_la_cimentacion()))
    movida = versiones.arbol_del_archivo(leer(utiles.muros_del_edificio_1_al_2()))
    dentro_del_1 = versiones.arbol_del_archivo(leer(utiles.edificio_3_dentro_del_1()))

    assert anidada.anidadas([23, 21, 13, 11]) == {21: 23}
    assert anidada.fuera_del_lote([23, 21], 20, nivel=2) == []
    assert _ids(movida.fuera_del_lote([23, 21], 20, nivel=2)) == [21]
    assert movida.anidadas([23, 21, 13, 11]) == {}
    assert _ids(dentro_del_1.lotes(2)) == [20, 10]
