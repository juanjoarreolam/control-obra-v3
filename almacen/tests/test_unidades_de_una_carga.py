"""Las unidades de compra de una carga (`unidades.definir_varias`): se dan de alta juntas, cada
nombre del catálogo resuelto una sola vez. Queda lo que dejaría `definir` con cada una, en su
orden (el nombre nuevo como lo escribió la primera, la unidad de Opus como la escribe Opus, cada
unidad con su renglón del historial), todas o ninguna, y a la base se le pide lo mismo sean las
que sean (la cuenta es de consultas, no de tiempo)."""

from decimal import Decimal as D

import pytest
from django.db import connection, transaction
from django.db.models import F
from django.test.utils import CaptureQueriesContext

from almacen import unidades
from almacen.models import CambioDeUnidadDeCompra, NombreDeUnidad, UnidadDeCompra
from almacen.tests.test_libro import _insumo
from obras.tests.utiles import crear_administrador, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db


class _Obras:
    """Arboleda, con cemento en toneladas, arena, cal y una revolvedora; y Fresnos, que comparte
    el cemento («TON.») y trae varilla en PZA. El cemento ya tiene el saco, y «Cubeta» está en el
    catálogo sin unidad de compra."""

    def __init__(self):
        self.arboleda, self.fresnos = crear_obra("Arboleda"), crear_obra("Fresnos")
        self.compras, self.otra = crear_usuario("compras"), crear_usuario("otra")
        self.cemento = _insumo(self.arboleda, "MAT-CEM", "ton")
        self.arena = _insumo(self.arboleda, "MAT-ARE", "m3")
        self.cal = _insumo(self.arboleda, "MAT-CAL", "kg")
        self.revolvedora = _insumo(self.arboleda, "EQ-REV", "hora")
        self.cemento_de_fresnos = _insumo(self.fresnos, "MAT-CEM", "TON.")
        _insumo(self.fresnos, "MAT-VAR", "PZA")
        self.saco = unidades.definir(self.otra, self.cemento, "SACO", D("0.05"))
        unidades.agregar_nombre(crear_administrador(), "Cubeta", obra=self.fresnos)

    def altas(self) -> list[tuple]:
        return [
            (self.arena, "Saco.", D("0.03")),  # del catálogo, nueva para la arena
            (self.arena, " cubeta", D("0.019")),  # del catálogo, sin unidad de compra todavía
            (self.cemento, "Tarima", D("2")),  # nombre nuevo
            (self.arena, "TARIMA.", D("1.5")),  # el mismo, en otra clave
            (self.cal, "pza", D("0.5")),  # la de Opus de la varilla: entra como la escribe Opus
            (self.cal, "Costal  de 25", D("25.0000000000")),
            (self.revolvedora, "Día", D("8")),
        ]


@pytest.fixture
def o():
    return _Obras()


def _como_quedan() -> dict[str, list[tuple]]:
    return {
        "catálogo": [
            (n.nombre, n.normalizado, n.revisado, n.agregado_por_id is None)
            for n in NombreDeUnidad.objects.order_by("pk")
        ],
        "unidades": [
            (str(u), u.clave, u.unidad_de_opus_normalizada, u.obra.nombre, u.revisada, u.quien)
            for u in UnidadDeCompra.objects.annotate(
                quien=F("dada_de_alta_por__username")
            ).order_by("pk")
        ],
        "historial": [
            (str(c.unidad), c.factor, c.descripcion, c.quien.username, c.obra.nombre)
            for c in CambioDeUnidadDeCompra.objects.order_by("pk")
        ],
    }


def test_queda_lo_mismo_que_al_darlas_de_alta_una_por_una(o):
    with transaction.atomic():
        una_por_una = [str(unidades.definir(o.compras, *alta)) for alta in o.altas()]
        dejaria = _como_quedan()
        transaction.set_rollback(True)
    assert UnidadDeCompra.objects.count() == 1  # lo de una por una se deshizo

    dadas = unidades.definir_varias(o.compras, o.altas())

    assert [str(u) for u in dadas] == una_por_una
    assert _como_quedan() == dejaria
    assert UnidadDeCompra.objects.count() == 8


def test_cada_unidad_queda_con_el_nombre_del_catalogo_y_su_renglon_del_historial(o):
    dadas = unidades.definir_varias(o.compras, o.altas())

    assert [(str(u), u.clave, u.obra, u.dada_de_alta_por, u.revisada) for u in dadas] == [
        ("1 SACO = 0.03 m3", "MAT-ARE", o.arboleda, o.compras, False),
        ("1 Cubeta = 0.019 m3", "MAT-ARE", o.arboleda, o.compras, False),
        ("1 Tarima = 2 ton", "MAT-CEM", o.arboleda, o.compras, False),
        ("1 Tarima = 1.5 m3", "MAT-ARE", o.arboleda, o.compras, False),
        ("1 PZA = 0.5 kg", "MAT-CAL", o.arboleda, o.compras, False),
        ("1 Costal de 25 = 25 kg", "MAT-CAL", o.arboleda, o.compras, False),
        ("1 Día = 8 hora", "EQ-REV", o.arboleda, o.compras, False),
    ]
    assert list(UnidadDeCompra.objects.exclude(pk=o.saco.pk).order_by("pk")) == dadas
    assert [
        (c.unidad, c.factor, c.descripcion, c.quien, c.obra)
        for c in CambioDeUnidadDeCompra.objects.exclude(unidad=o.saco).order_by("pk")
    ] == [
        (dadas[0], D("0.03"), "Dio de alta 1 SACO = 0.03 m3.", o.compras, o.arboleda),
        (dadas[1], D("0.019"), "Dio de alta 1 Cubeta = 0.019 m3.", o.compras, o.arboleda),
        (dadas[2], D("2"), "Dio de alta 1 Tarima = 2 ton.", o.compras, o.arboleda),
        (dadas[3], D("1.5"), "Dio de alta 1 Tarima = 1.5 m3.", o.compras, o.arboleda),
        (dadas[4], D("0.5"), "Dio de alta 1 PZA = 0.5 kg.", o.compras, o.arboleda),
        (dadas[5], D("25"), "Dio de alta 1 Costal de 25 = 25 kg.", o.compras, o.arboleda),
        (dadas[6], D("8"), "Dio de alta 1 Día = 8 hora.", o.compras, o.arboleda),
    ]
    # Al catálogo entra cada nombre una vez; la unidad de Opus, ya revisada.
    assert [
        (n.nombre, n.revisado)
        for n in NombreDeUnidad.objects.exclude(normalizado__in=["SACO", "CUBETA"]).order_by("pk")
    ] == [("Tarima", False), ("PZA", True), ("Costal de 25", False), ("Día", False)]
    # La comparte la otra obra con la clave.
    assert [str(u) for u in unidades.de(o.cemento_de_fresnos)] == [
        "1 SACO = 0.05 ton",
        "1 Tarima = 2 ton",
    ]


def _rechazo(o, *altas) -> unidades.UnidadRechazada:
    """El rechazo de darlas de alta juntas, que no deja ninguna."""
    antes = _como_quedan()
    with pytest.raises(unidades.UnidadRechazada) as rechazo:
        unidades.definir_varias(o.compras, [(o.arena, "Lata", D("0.019")), *altas])
    assert _como_quedan() == antes
    return rechazo.value


def test_la_unidad_que_la_clave_ya_tiene_rechaza_la_carga_y_no_da_de_alta_ninguna(o):
    rechazo = _rechazo(o, (o.cemento_de_fresnos, "saco.", D("0.06")))

    assert isinstance(rechazo, unidades.YaExiste)
    assert rechazo.unidad == o.saco
    assert str(rechazo) == "La unidad «SACO» ya existe para la clave MAT-CEM: 1 SACO = 0.05 ton."
    # Sin la que choca, la lata sí se da de alta.
    (lata,) = unidades.definir_varias(o.compras, [(o.arena, "Lata", D("0.019"))])
    assert str(lata) == "1 Lata = 0.019 m3"


def test_la_misma_unidad_dos_veces_en_la_carga_se_rechaza_como_la_que_ya_existe(o):
    dos_veces = [(o.cemento, "Tarima", D("2")), (o.cemento_de_fresnos, "tarima.", D("3"))]

    rechazo = _rechazo(o, *dos_veces)

    assert isinstance(rechazo, unidades.YaExiste)
    assert str(rechazo) == "La unidad «Tarima» ya existe para la clave MAT-CEM: 1 Tarima = 2 ton."


@pytest.mark.parametrize(
    ("nombre", "factor", "mensaje"),
    [
        ("Ton.", "2", "«Ton.» es la unidad de Opus de «MAT-CEM Insumo MAT-CEM»."),
        ("Tarima", "0", "El factor debe ser mayor que cero."),
        (" . ", "2", "Escribe el nombre de la unidad."),
    ],
)
def test_lo_que_definir_rechaza_tambien_rechaza_la_carga(o, nombre, factor, mensaje):
    rechazo = _rechazo(o, (o.cemento, nombre, D(factor)))

    assert not isinstance(rechazo, unidades.YaExiste)
    assert str(rechazo) == mensaje


def test_de_varios_rechazos_se_lanza_el_primero_en_su_orden(o):
    ya_existe, sin_factor = (o.cemento, "saco", D("0.06")), (o.cal, "Costal", D("0"))

    assert isinstance(_rechazo(o, ya_existe, sin_factor), unidades.YaExiste)
    assert str(_rechazo(o, sin_factor, ya_existe)) == "El factor debe ser mayor que cero."


def _consultas(quien, altas) -> list[str]:
    with CaptureQueriesContext(connection) as consultas:
        unidades.definir_varias(quien, altas)
    return [c["sql"] for c in consultas.captured_queries]


def test_a_la_base_se_le_pide_lo_mismo_con_una_unidad_en_3_claves_que_en_300(o):
    def en(prefijo: str, claves: int, nombre: str) -> list[tuple]:
        return [
            (_insumo(o.arboleda, f"{prefijo}-{i:03d}", "PZA"), nombre, D(2 + i))
            for i in range(claves)
        ]

    pocas, muchas = en("A", 3, "Caja"), en("B", 300, "Bolsa")

    en_pocas, en_muchas = _consultas(o.compras, pocas), _consultas(o.compras, muchas)

    assert len(en_muchas) == len(en_pocas)
    for tabla in ("nombredeunidad", "unidaddecompra", "cambiodeunidaddecompra"):
        assert sum(f'INSERT INTO "almacen_{tabla}"' in sql for sql in en_muchas) == 1, tabla
    bolsas = UnidadDeCompra.objects.filter(del_catalogo__nombre="Bolsa").order_by("pk")
    assert [(u.clave, u.factor) for u in bolsas] == [(f"B-{i:03d}", 2 + i) for i in range(300)]
    assert CambioDeUnidadDeCompra.objects.filter(unidad__in=bolsas).count() == 300
    # Con el nombre ya en el catálogo tampoco crece, y sin altas no se pregunta nada.
    otras = [(_insumo(o.arboleda, f"C-{i:03d}", "PZA"), "bolsa", D(2)) for i in range(300)]
    assert len(_consultas(o.compras, otras)) <= len(en_muchas)
    assert [sql for sql in _consultas(o.compras, []) if "SAVEPOINT" not in sql] == []
