"""El ayudante que cuenta los árboles y las lecturas de todas las partidas vigentes
(`tests/consultas.py`) decide por lo que cada consulta trae, no por la forma de su SQL (#601).

En la obra sintética (`compras.tests.utiles.arboleda`) hay seis partidas vigentes, dos por lote:
«todas» y «las de un lote» son cantidades distintas."""

import pytest
from django.contrib.auth import get_user_model
from django.db.models import Value

from compras.tests.utiles import EDIFICIOS, arboleda
from obras.asignaciones import asignaciones_de
from obras.models import Asignacion, Obra
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, versiones, vigente
from presupuesto.models import Lote, PartidaDeControl, Presupuesto, RenglonDeVersion
from presupuesto.tests.utiles import (
    edificio,
    losa,
    modificado_en_opus,
    obra_de_dos_presupuestos,
    prototipo_de_cimentacion_y_losas,
    publicar_sintetico,
    renglon_de_opus,
)
from tests.consultas import (
    Conteo,
    alrededor_del_candado,
    altas_de,
    anotar_consultas,
    contar,
    partidas_leidas,
    roles_leidos,
    superficie,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def g():
    """La obra sintética: un prototipo de tres edificios, cada uno con «Muros» y
    «Cimentación»."""
    return arboleda()


def _contado(hacer) -> tuple[Conteo, object]:
    with anotar_consultas() as consultas:
        resultado = hacer()
    return contar(consultas), resultado


def _del_lote(g, edificio: int) -> list:
    """Las dos partidas del lote del edificio. Fuera de lo contado: `g.muros` lee todas."""
    return [g.cimentacion(edificio), g.muros(edificio)]


def test_las_partidas_vigentes_sin_solo_cuentan_una_lectura_y_las_de_un_lote_ninguna(g):
    p, del_1 = g.presupuesto, _del_lote(g, 1)

    todas, leidas = _contado(lambda: vigente.partidas(p))
    del_lote, de_esas = _contado(lambda: vigente.partidas(p, solo=del_1))

    assert todas == Conteo(arboles=0, lecturas=1)
    assert del_lote == Conteo(arboles=0, lecturas=0)
    # Control: leyeron partidas de verdad, todas y las del lote.
    assert len(leidas) == len(EDIFICIOS) * 2
    assert len(de_esas) == 2


def test_las_partidas_leidas_ven_la_lectura_acotada_y_no_el_conteo_ni_las_claves(g):
    p, del_1 = g.presupuesto, _del_lote(g, 1)

    with anotar_consultas() as acotadas:
        vigente.partidas(p, solo=del_1)
        vigente.cuantas_partidas(p)
        # La de las claves con réplicas que lee `vigente.estado_de_las_partidas`.
        con_replicas = vigente._claves_con_replicas(p)
    with anotar_consultas() as todas:
        vigente.partidas(p)

    assert contar(acotadas) == Conteo(arboles=0, lecturas=0)
    # Las dos del lote: el conteo y la lista ligera de las claves con réplicas no traen partidas.
    assert partidas_leidas(acotadas) == 2
    assert partidas_leidas(todas) == len(EDIFICIOS) * 2
    assert len(con_replicas) == 2  # control: la lista ligera sí trajo filas


def test_el_tramo_desde_la_raiz_cuenta_una_lectura_y_el_de_un_lote_ninguna(g):
    p = g.presupuesto
    raiz = versiones.arbol_de(versiones.vigente_de(p)).raiz.renglon_id
    lote = g.muros(1).lote.renglon_id

    desde_la_raiz, todas = _contado(lambda: vigente.partidas_alrededor(p, raiz, []))
    del_lote, de_esas = _contado(lambda: vigente.partidas_alrededor(p, lote, []))

    assert desde_la_raiz == Conteo(arboles=0, lecturas=1)
    assert del_lote == Conteo(arboles=0, lecturas=0)
    # Control: el tramo de la raíz trajo las seis; el del lote, sus dos.
    assert len(set(todas.values())) == len(EDIFICIOS) * 2
    assert set(de_esas.values()) == set(_del_lote(g, 1))


def test_la_lista_de_pk_con_todas_cuenta_y_la_de_un_lote_no(g):
    """`vigente.explosion_por_partida` lee las pedidas por su pk y, para las anidadas, el tramo
    entre la primera y la última: con todas, las dos traen las seis."""
    todas, del_1 = vigente.partidas(g.presupuesto), _del_lote(g, 1)

    con_todas, de_todas = _contado(lambda: vigente.explosion_por_partida(todas))
    con_las_del_lote, del_lote = _contado(lambda: vigente.explosion_por_partida(del_1))

    assert con_todas == Conteo(arboles=0, lecturas=2)
    assert con_las_del_lote == Conteo(arboles=0, lecturas=0)
    # Control: las dos explotaron sus partidas.
    assert set(de_todas) == set(todas)
    assert set(del_lote) == set(del_1)


def test_la_lectura_ligera_con_las_retiradas_cuenta_una_lectura(g):
    """Partidas de control lee una vez las del presupuesto, vigentes y retiradas, sin su lugar en
    el árbol (`partidas._Contexto`), y arma el árbol."""
    publicar_sintetico(g.obra, modificado_en_opus())  # el Edificio 3 pierde «Muros»
    p = g.presupuesto
    assert vigente.cuantas_partidas(p) == len(EDIFICIOS) * 2 - 1  # control: una retirada

    with anotar_consultas() as consultas:
        partidas.conceptos_sin_partida(p)

    assert contar(consultas) == Conteo(arboles=1, lecturas=1)
    # Control: alguna trajo las seis, con la retirada: más que las vigentes.
    assert len(EDIFICIOS) * 2 in [c.filas for c in consultas]


def test_la_de_un_lote_con_la_forma_de_la_de_todas_no_cuenta(g):
    """Con su lugar en el árbol, por su presupuesto y sin lista de pk, pero solo las de un lote:
    trae dos de seis."""
    p, lote = g.presupuesto, g.muros(1).lote
    del_lote = PartidaDeControl.objects.filter(presupuesto=p, lote=lote).annotate(
        orden=Value(0), fin=Value(0)
    )

    conteo, leidas = _contado(lambda: list(del_lote))

    assert conteo == Conteo(arboles=0, lecturas=0)
    assert set(leidas) == set(_del_lote(g, 1))  # control: sí las leyó


def test_todos_los_renglones_de_la_version_cuentan_un_arbol_con_un_tramo_o_sin_el(g):
    version = versiones.vigente_de(g.presupuesto)
    raiz = _tramo(version, versiones.arbol_de(version).raiz.renglon_id)
    lote = _tramo(version, g.muros(1).lote.renglon_id)

    sin_tramo, arbol = _contado(lambda: versiones.arbol_de(version))
    desde_la_raiz, entero = _contado(lambda: versiones.arbol_de(version, tramos=[raiz]))
    del_lote, tramo = _contado(lambda: versiones.arbol_de(version, tramos=[lote]))

    assert sin_tramo == desde_la_raiz == Conteo(arboles=1, lecturas=0)
    assert del_lote == Conteo(arboles=0, lecturas=0)
    # Control: el tramo del lote leyó renglones, menos que el árbol.
    assert 0 < len(tramo) < len(arbol) == len(entero)


def _tramo(version, renglon_id) -> tuple[int, int]:
    """(orden, fin) del renglón en la versión: él y lo que cuelga de él."""
    return (
        RenglonDeVersion.objects.filter(version=version, renglon=renglon_id)
        .values_list("orden", "fin")
        .get()
    )


def test_un_conteo_o_un_exists_de_las_partidas_no_cuenta(g):
    """Traen una fila que no es una partida."""
    p = g.presupuesto

    contadas, cuantas = _contado(lambda: vigente.cuantas_partidas(p))
    hay, alguna = _contado(lambda: PartidaDeControl.objects.filter(presupuesto=p).exists())

    assert contadas == hay == Conteo(arboles=0, lecturas=0)
    assert (cuantas, alguna) == (len(EDIFICIOS) * 2, True)  # control


# Por el camino que sea (spec #599, Solution 1): cada camino trae las seis partidas, y el mismo
# camino acotado al lote del Edificio 1 trae dos.
_FILTROS = {
    "por la obra": lambda g: PartidaDeControl.objects.filter(presupuesto__obra=g.obra),
    "las de la obra, retiradas incluidas": lambda g: vigente.partidas_de_la_obra(g.obra),
    "por sus lotes": lambda g: PartidaDeControl.objects.filter(
        lote__in=Lote.objects.filter(renglon__presupuesto=g.presupuesto).values("pk")
    ),
    "su presupuesto en una subconsulta": lambda g: PartidaDeControl.objects.filter(
        presupuesto__in=Presupuesto.objects.filter(obra=g.obra).values("pk")
    ),
    "sin filtro": lambda g: PartidaDeControl.objects.all(),
}
_LECTURAS = {
    "sin su pk": lambda consulta, _: list(consulta.values_list("renglon", "lote")),
    "de a poco": lambda consulta, _: list(consulta.iterator()),
    "en dos mitades": lambda consulta, lote: list(
        consulta.filter(lote=lote).union(consulta.exclude(lote=lote))
    ),
}


@pytest.mark.parametrize("filtro", list(_FILTROS))
def test_las_que_traen_todas_sin_nombrar_su_presupuesto_cuentan_una_lectura(g, filtro):
    consulta, lote = _FILTROS[filtro](g), g.muros(1).lote

    todas, traidas = _contado(lambda: list(consulta))
    del_lote, de_esas = _contado(lambda: list(consulta.filter(lote=lote)))

    assert todas == Conteo(arboles=0, lecturas=1)
    assert del_lote == Conteo(arboles=0, lecturas=0)
    # Control: trajeron las seis y las dos del lote.
    assert {p.pk for p in traidas} == {p.pk for p in vigente.partidas(g.presupuesto)}
    assert set(de_esas) == set(_del_lote(g, 1))


@pytest.mark.parametrize("lectura", list(_LECTURAS))
def test_las_que_traen_todas_sin_su_pk_de_a_poco_o_en_dos_mitades_cuentan_una_lectura(g, lectura):
    leer, lote = _LECTURAS[lectura], g.muros(1).lote
    del_presupuesto = PartidaDeControl.objects.filter(presupuesto=g.presupuesto)

    todas, traidas = _contado(lambda: leer(del_presupuesto, lote))
    del_lote, de_esas = _contado(lambda: leer(del_presupuesto.filter(lote=lote), lote))

    assert todas == Conteo(arboles=0, lecturas=1)
    assert del_lote == Conteo(arboles=0, lecturas=0)
    assert (len(traidas), len(de_esas)) == (len(EDIFICIOS) * 2, 2)  # control


def test_el_arbol_sin_el_renglon_o_con_su_version_en_una_subconsulta_cuenta(g):
    version = versiones.vigente_de(g.presupuesto)
    lote = _tramo(version, g.muros(1).lote.renglon_id)
    sin_el_renglon = RenglonDeVersion.objects.filter(version=version).values_list("orden", "fin")
    en_una_subconsulta = RenglonDeVersion.objects.filter(
        version__in=Presupuesto.objects.filter(pk=g.presupuesto.pk).values("vigente")
    )

    for consulta in (sin_el_renglon, en_una_subconsulta):
        entero, arbol = _contado(lambda consulta=consulta: list(consulta))
        del_lote, tramo = _contado(
            lambda consulta=consulta: list(consulta.filter(orden__range=lote))
        )

        assert entero == Conteo(arboles=1, lecturas=0)
        assert del_lote == Conteo(arboles=0, lecturas=0)
        # Control: el árbol trajo todos los renglones de la versión; el tramo, menos.
        assert len(arbol) == RenglonDeVersion.objects.filter(version=version).count()
        assert 0 < len(tramo) < len(arbol)


def test_la_lista_de_pk_de_dos_presupuestos_cuenta_solo_si_trae_todas_las_de_alguno():
    """Dos de la vivienda y una de la urbanización no son todas las de ninguno, aunque sean más
    que las que tiene la urbanización."""
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    vivienda, urbanizacion = obra_de_dos_presupuestos(obra)
    partidas.elegir(
        control, vivienda, [renglon_de_opus(vivienda, edificio(1) + i) for i in (100, 200)]
    )
    partidas.elegir(control, urbanizacion, [renglon_de_opus(urbanizacion, i) for i in (10, 21)])
    de_vivienda, de_urbanizacion = vigente.partidas(vivienda), vigente.partidas(urbanizacion)
    assert len(de_urbanizacion) == 2 < len(de_vivienda)  # control
    sin_todas = [p.pk for p in [*de_vivienda[:2], de_urbanizacion[0]]]
    con_todas = [*sin_todas, de_urbanizacion[1].pk]

    mezcla, leidas = _contado(lambda: list(PartidaDeControl.objects.filter(pk__in=sin_todas)))
    con_las_dos, _ = _contado(lambda: list(PartidaDeControl.objects.filter(pk__in=con_todas)))

    assert mezcla == Conteo(arboles=0, lecturas=0)
    assert len(leidas) == 3  # control: más que las dos de la urbanización
    assert con_las_dos == Conteo(arboles=0, lecturas=1)


def test_una_lectura_de_todas_cuenta_contra_las_de_antes_o_las_de_despues_de_la_captura():
    """Tres edificios con «LOSA N1» de partida en cada uno. Una captura las lee por su pk y luego
    elige la «LOSA N2», con sus réplicas: leyó todas las de antes, aunque después sean seis. Otra
    lee las seis y luego quita la «LOSA N2»: leyó todas las de después, aunque antes fueran
    seis."""
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    p = prototipo_de_cimentacion_y_losas(obra, edificios=3)
    partidas.elegir(control, p, [renglon_de_opus(p, losa(1, 1))])
    tres = vigente.partidas(p)

    with anotar_consultas() as al_elegir:
        vigente.partidas(p, solo=tres)
        leidas = len(al_elegir)
        partidas.elegir(control, p, [renglon_de_opus(p, losa(1, 2))])
    seis = vigente.partidas(p)
    with anotar_consultas() as al_quitar:
        vigente.partidas(p, solo=seis)
        releidas = len(al_quitar)
        partidas.quitar(control, next(x for x in seis if x.renglon.opus_id == losa(1, 2)))

    assert contar(al_elegir[:leidas]) == Conteo(arboles=0, lecturas=1)
    assert contar(al_quitar[:releidas]) == Conteo(arboles=0, lecturas=1)
    # Control: elegir sumó tres partidas y quitar las volvió a quitar.
    assert (len(tres), len(seis), vigente.cuantas_partidas(p)) == (3, 6, 3)


def test_un_tramo_de_lo_anotado_se_cuenta_solo(g):
    p, del_1 = g.presupuesto, _del_lote(g, 1)

    with anotar_consultas() as consultas:
        vigente.partidas(p, solo=del_1)
        partir = len(consultas)
        vigente.partidas(p)

    assert contar(consultas[:partir]) == Conteo(arboles=0, lecturas=0)
    assert contar(consultas[partir:]) == Conteo(arboles=0, lecturas=1)


def test_alrededor_del_candado_de_un_modelo_parte_en_el_primero_de_su_tabla(g):
    p = g.presupuesto

    with anotar_consultas() as consultas:
        vigente.cuantas_partidas(p)
        Presupuesto.objects.select_for_update().get(pk=p.pk)
        vigente.partidas(p)
        Presupuesto.objects.select_for_update().get(pk=p.pk)  # quien guarda vuelve a pedirlo

    antes, bajo = alrededor_del_candado(consultas, de=Presupuesto)
    assert contar(antes) == Conteo(arboles=0, lecturas=0)
    assert contar(bajo) == Conteo(arboles=0, lecturas=1)
    # Sin `de`, el candado es uno y el de la obra; con el de otra tabla, tampoco parte.
    with pytest.raises(ValueError):
        alrededor_del_candado(consultas)
    with pytest.raises(AssertionError):
        alrededor_del_candado(consultas, de=Obra)


def test_las_altas_de_un_modelo_cuentan_sus_insert_y_no_sus_lecturas_ni_los_de_otro():
    with anotar_consultas() as consultas:
        crear_usuario("una")
        crear_usuario("otra")
        list(get_user_model().objects.all())

    assert altas_de(consultas, get_user_model()) == 2
    assert altas_de(consultas, Obra) == 0


def test_la_superficie_quita_las_subconsultas_y_deja_los_parentesis_de_las_condiciones():
    sql = (
        "SELECT a, COALESCE((SELECT x FROM t WHERE (y = ')')), 1) AS \"orden\" FROM p "
        "WHERE (EXISTS(SELECT 1 FROM q WHERE (z IN (SELECT 2))) AND p.c = 'a(b')"
    )

    assert superficie(sql) == (
        "SELECT a, COALESCE((…), 1) AS \"orden\" FROM p WHERE (EXISTS(…) AND p.c = 'a(b')"
    )


# --- Las lecturas de roles asignados (spec #702) ---------------------------------------------


def test_la_fuente_de_los_permisos_lee_los_roles_de_su_usuario_aunque_no_tenga(g):
    sin_roles = crear_usuario("sin-roles")

    with anotar_consultas() as consultas:
        asignaciones_de(g.compras)
        asignaciones_de(sin_roles)

    assert roles_leidos(consultas) == 2
    assert roles_leidos(consultas[:1], de=g.compras) == 1
    assert roles_leidos(consultas[:1], de=g.residente.pk) == 0
    assert roles_leidos(consultas[1:], de=sin_roles) == 1
    assert roles_leidos(consultas[1:], de=g.compras) == 0


def test_los_roles_de_una_obra_leen_los_de_quien_tiene_rol_en_ella(g):
    solo_en_otra = crear_usuario("compras-rm")
    asignar(solo_en_otra, "compras", crear_obra("Real de Minas"))

    with anotar_consultas() as consultas:
        list(Asignacion.objects.filter(obra=g.obra).select_related("rol"))

    assert roles_leidos(consultas) == 1
    assert roles_leidos(consultas, de=g.compras) == roles_leidos(consultas, de=g.residente) == 1
    assert roles_leidos(consultas, de=solo_en_otra) == 0


def test_los_roles_de_varios_usuarios_de_una_vez_leen_los_de_cada_uno(g):
    with anotar_consultas() as consultas:
        list(
            get_user_model()
            .objects.filter(pk__in=[g.compras.pk, g.residente.pk])
            .prefetch_related("asignaciones__rol")
        )

    # La del usuario y la del rol no traen asignaciones: solo la del medio.
    assert len(consultas) == 3
    assert roles_leidos(consultas) == 1
    assert roles_leidos(consultas, de=g.compras) == roles_leidos(consultas, de=g.residente) == 1
    assert roles_leidos(consultas, de=g.direccion) == 0


def test_un_conteo_un_exists_o_la_subconsulta_de_otra_no_leen_roles(g):
    suyas = Asignacion.objects.filter(usuario=g.compras)

    with anotar_consultas() as no_leen:
        suyas.count()
        suyas.exists()
        list(
            get_user_model().objects.filter(
                pk__in=Asignacion.objects.filter(obra=g.obra).values("usuario")
            )
        )
    with anotar_consultas() as leen:
        list(suyas)

    assert len(no_leen) == 3
    assert roles_leidos(no_leen) == 0
    assert roles_leidos(leen, de=g.compras) == 1  # control: la misma, trayendo sus filas
