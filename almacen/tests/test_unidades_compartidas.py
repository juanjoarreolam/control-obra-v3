"""Unidades de compra compartidas por clave (ADR 0019): una unidad dada de alta para un insumo
en una obra aplica a todo insumo con su clave y su unidad de Opus, en cualquier obra, y su nombre
es uno del catálogo de unidades."""

from dataclasses import dataclass
from decimal import Decimal as D

import pytest

from almacen import ajustes, conteos, libro, salidas, traspasos, unidades
from almacen.models import MotivoDeAjuste
from almacen.tests.test_libro import _insumo
from almacen.tests.test_salidas import obra_con_almacen
from obras.tests.utiles import crear_obra, crear_usuario


@pytest.mark.parametrize(
    ("uno", "otro"),
    [
        ("pza.", "PZA"),
        ("Pza", "PZA"),
        ("camión", "CAMION"),
        ("m 3", "M3"),
        ("Rollo 100 m.", "rollo100m"),
    ],
)
def test_dos_nombres_son_el_mismo_sin_mayusculas_acentos_espacios_ni_puntos(uno, otro):
    assert unidades.mismo_nombre(uno, otro)


@pytest.mark.parametrize(("uno", "otro"), [("PZA", "PZAS"), ("M3", "M2"), ("caja", "cajon")])
def test_dos_nombres_distintos_no_son_el_mismo(uno, otro):
    assert not unidades.mismo_nombre(uno, otro)


@dataclass
class _Tres:
    """Tres obras con el cemento MAT-CEM: Arboleda y Fresnos en bulto (Fresnos lo escribe
    «Bulto.»), y Mezquital en kg; y la arena de Arboleda, de otra clave."""

    compras: object
    arboleda: object
    fresnos: object
    mezquital: object
    cemento: object  # de Arboleda
    cemento_fresnos: object
    cemento_mezquital: object
    arena: object  # de Arboleda


@pytest.fixture
def o():
    arboleda, fresnos, mezquital = (crear_obra(n) for n in ("Arboleda", "Fresnos", "Mezquital"))
    return _Tres(
        crear_usuario("compras"),
        arboleda,
        fresnos,
        mezquital,
        _insumo(arboleda, "MAT-CEM", "bulto"),
        _insumo(fresnos, "MAT-CEM", "Bulto."),
        _insumo(mezquital, "MAT-CEM", "kg"),
        _insumo(arboleda, "MAT-ARE", "m3"),
    )


@pytest.mark.django_db
def test_la_unidad_de_una_obra_aplica_en_otra_con_su_clave_y_su_unidad_de_opus(o):
    saco = unidades.definir(o.compras, o.cemento, "saco", D("0.00672"))
    costal = unidades.definir(o.compras, o.cemento_mezquital, "costal", D("50"))
    lata = unidades.definir(o.compras, o.arena, "lata", D("0.019"))

    assert unidades.de(o.cemento_fresnos) == [saco]
    assert unidades.de(o.cemento) == [saco]
    # Mezquital tiene el cemento en kg: el saco (contra bulto) no le aplica; el costal, sí.
    assert unidades.de(o.cemento_mezquital) == [costal]
    assert unidades.por_insumo([o.cemento, o.cemento_fresnos, o.cemento_mezquital, o.arena]) == {
        o.cemento.pk: [saco],
        o.cemento_fresnos.pk: [saco],
        o.cemento_mezquital.pk: [costal],
        o.arena.pk: [lata],
    }
    assert unidades.aplica(saco, o.cemento_fresnos)
    assert not unidades.aplica(saco, o.cemento_mezquital)
    assert not unidades.aplica(saco, o.arena)
    assert unidades.aplica(costal, o.cemento_mezquital)


@pytest.mark.django_db
def test_dar_de_alta_un_nombre_que_la_clave_ya_tiene_responde_ya_existe_con_su_equivalencia(o):
    pza = unidades.definir(o.compras, o.cemento, "PZA", D("0.00672"))

    for escrito in ("pza.", "Pza", " P za "):
        with pytest.raises(unidades.YaExiste) as rechazo:
            unidades.definir(o.compras, o.cemento_fresnos, escrito, D("0.007"))
        assert rechazo.value.unidad == pza
        assert str(rechazo.value) == (
            "La unidad «PZA» ya existe para la clave MAT-CEM: 1 PZA = 0.00672 bulto."
        )
    assert unidades.de(o.cemento_fresnos) == [pza]
    # Control: en Mezquital (kg) la clave no la tiene; se da de alta con el nombre del catálogo.
    en_kilos = unidades.definir(o.compras, o.cemento_mezquital, "pza.", D("6.72"))
    assert (en_kilos.nombre, en_kilos.factor) == ("PZA", D("6.72"))
    assert unidades.de(o.cemento_mezquital) == [en_kilos]


@pytest.mark.django_db
def test_la_unidad_de_opus_del_insumo_no_se_da_de_alta_como_unidad_de_compra(o):
    for escrito in ("BULTO", "bulto.", "Bultó"):
        with pytest.raises(unidades.UnidadRechazada, match="es la unidad de Opus"):
            unidades.definir(o.compras, o.cemento_fresnos, escrito, D("1"))
    assert unidades.de(o.cemento_fresnos) == []

    # Control: en Mezquital (kg) el bulto sí es unidad de compra, con el nombre como lo escribe
    # Opus en el primer insumo que lo trae, y ya revisado; un nombre nuevo, por revisar.
    bulto = unidades.definir(o.compras, o.cemento_mezquital, "BULTO.", D("50"))
    costal = unidades.definir(o.compras, o.cemento_mezquital, "Costal", D("25"))
    assert [(u.nombre, u.del_catalogo.revisado) for u in unidades.de(o.cemento_mezquital)] == [
        ("bulto", True),
        ("Costal", False),
    ]
    assert unidades.catalogo() == ["bulto", "Costal", "kg", "m3"]
    assert bulto.factor == D("50") and costal.factor == D("25")


@pytest.mark.django_db
def test_la_unidad_guarda_quien_la_dio_de_alta_desde_que_obra_y_queda_por_revisar(o):
    residente = crear_usuario("residente")

    saco = unidades.definir(residente, o.cemento_fresnos, "saco", D("0.025"))
    unidades.cambiar_factor(o.compras, saco, D("0.0254"), obra=o.arboleda)

    saco.refresh_from_db()
    assert (saco.dada_de_alta_por, saco.obra, saco.revisada) == (residente, o.fresnos, False)
    assert [(c.quien, c.obra, c.descripcion) for c in saco.cambios.all()] == [
        (o.compras, o.arboleda, "Cambió 1 saco de 0.025 a 0.0254 Bulto.."),
        (residente, o.fresnos, "Dio de alta 1 saco = 0.025 Bulto.."),
    ]


@pytest.mark.django_db
def test_revisarla_la_marca_revisada_con_su_nombre_nuevo_una_sola_vez_y_desde_que_obra(o):
    admin = crear_usuario("admin", es_administrador=True)
    costal = unidades.definir(o.compras, o.cemento, "Costal", D("0.5"))
    de_arena = unidades.definir(o.compras, o.arena, "costal.", D("0.04"))  # el mismo nombre

    unidades.revisar(admin, costal, obra=o.fresnos)
    unidades.revisar(admin, costal, obra=o.mezquital)  # ya revisada: nada

    costal.refresh_from_db()
    de_arena.refresh_from_db()
    assert (costal.revisada, costal.del_catalogo.revisado, costal.factor) == (True, True, D("0.5"))
    assert (de_arena.revisada, de_arena.del_catalogo.revisado) == (False, True)
    assert [(c.quien, c.obra, c.descripcion) for c in costal.cambios.all()] == [
        (admin, o.fresnos, "Revisó 1 Costal = 0.5 bulto."),
        (o.compras, o.arboleda, "Dio de alta 1 Costal = 0.5 bulto."),
    ]


@pytest.fixture
def dos():
    """Arboleda y Fresnos con el mismo presupuesto (las mismas claves, en las mismas unidades
    de Opus), con 10 bulto de cemento en Arboleda; el kilo del cemento y la lata de la arena se
    dieron de alta en Fresnos."""
    arboleda, fresnos = obra_con_almacen("Arboleda"), obra_con_almacen("Fresnos")
    arboleda.entra("MAT-CEM", "10")
    quien = fresnos.almacenista
    kilo = unidades.definir(quien, fresnos.insumo("MAT-CEM"), "kilo", D("0.02"))
    lata = unidades.definir(quien, fresnos.insumo("MAT-ARE"), "lata", D("0.019"))
    return arboleda, fresnos, kilo, lata


@pytest.mark.django_db
def test_la_salida_acepta_la_unidad_que_aplica_y_rechaza_la_de_otra_clave(dos):
    arboleda, _, kilo, lata = dos
    cemento = arboleda.insumo("MAT-CEM")

    def sacar(unidad):
        return salidas.registrar(
            arboleda.almacenista, cemento, arboleda.muros(1), D("50"), unidad=unidad, recibe="Ana"
        )

    with pytest.raises(salidas.SalidaRechazada, match="«lata» no es una unidad"):
        sacar(lata)
    salida = sacar(kilo)
    assert (salida.unidad, salida.factor, salida.cantidad_en_opus) == ("kilo", D("0.02"), D("1"))


@pytest.mark.django_db
def test_el_traspaso_acepta_la_unidad_que_aplica_y_rechaza_la_de_otra_clave(dos):
    arboleda, fresnos, kilo, lata = dos
    cemento = arboleda.insumo("MAT-CEM")

    def enviar(unidad):
        return traspasos.enviar(
            arboleda.almacenista,
            arboleda.obra,
            fresnos.obra,
            [traspasos.PorEnviar(cemento, D("100"), unidad)],
        )

    with pytest.raises(traspasos.TraspasoRechazado, match=r"1 lata = 0\.019 m3 no es de"):
        enviar(lata)
    (renglon,) = enviar(kilo).renglones.all()
    assert (renglon.unidad, renglon.factor) == ("kilo", D("0.02"))
    assert libro.existencia(cemento) == D("8")


@pytest.mark.django_db
def test_el_ajuste_acepta_la_unidad_que_aplica_y_rechaza_la_de_otra_clave(dos):
    arboleda, _, kilo, lata = dos
    cemento = arboleda.insumo("MAT-CEM")

    def solicitar(unidad):
        return ajustes.solicitar(
            arboleda.almacenista,
            cemento,
            D("25"),
            en_mas=False,
            motivo=MotivoDeAjuste.MERMA,
            unidad=unidad,
        )

    with pytest.raises(ajustes.AjusteRechazado, match="«lata» no es una unidad"):
        solicitar(lata)
    ajuste = solicitar(kilo)
    assert (ajuste.unidad, ajuste.factor, ajuste.cantidad_en_opus) == ("kilo", D("0.02"), D("0.5"))


@pytest.mark.django_db
def test_el_conteo_acepta_la_unidad_que_aplica_y_rechaza_la_de_otra_clave(dos):
    arboleda, _, kilo, lata = dos
    conteo = conteos.crear(arboleda.almacenista, arboleda.obra)
    renglon = conteos.agregar(conteo.creado_por, conteo, arboleda.insumo("MAT-CEM"))

    with pytest.raises(conteos.ConteoRechazado, match="«lata» no es una unidad"):
        conteos.contar(renglon.conteo.creado_por, renglon, D("400"), unidad=lata)
    conteos.contar(renglon.conteo.creado_por, renglon, D("400"), unidad=kilo)
    renglon.refresh_from_db()
    assert (renglon.unidad, renglon.factor, renglon.contado_en_opus) == ("kilo", D("0.02"), D("8"))
