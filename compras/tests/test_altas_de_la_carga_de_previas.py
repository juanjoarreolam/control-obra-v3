"""Lo que da de alta la carga de compras previas (`compras.previas.cargar`): los proveedores y
las unidades de compra nuevas de su archivo, juntos y con la obra ya tomada. A la base se le pide
lo mismo traiga los proveedores distintos y las claves con unidad nueva que traiga, y queda lo que
dejaba darlos de alta fila por fila.

Las cuentas son de consultas, no de tiempo: lo que tarda depende de la máquina."""

import datetime
import io
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from almacen import unidades
from almacen.models import CambioDeUnidadDeCompra, NombreDeUnidad, UnidadDeCompra
from compras import previas, proveedores
from compras.models import Proveedor
from compras.tests.libros import llenar
from compras.tests.utiles import arboleda
from obras.tests.utiles import crear_administrador
from presupuesto.models import Insumo

pytestmark = pytest.mark.django_db

CEMENTO = {
    "clave": "MAT-CEM",
    "cantidad": 10,
    "unidad": "bulto",
    "precio": 210.5,
    "fecha": datetime.date(2026, 8, 14),
}
ARENA = {**CEMENTO, "clave": "MAT-ARE", "unidad": "m3"}


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def otra():
    return arboleda(obra="Otra", sufijo="-otra")


def _cargar(g, filas) -> tuple[list, list[str]]:
    """Las compras que carga el archivo con `filas` y lo que se le pidió a la base al cargarlo."""
    archivo = io.BytesIO(llenar(previas.plantilla(g.obra), *filas))
    with CaptureQueriesContext(connection) as consultas:
        cargadas = previas.cargar(g.compras, g.obra, archivo)
    return cargadas, [c["sql"] for c in consultas.captured_queries]


def _altas(consultas: list[str], tabla: str) -> int:
    return sum(f'INSERT INTO "{tabla}"' in sql for sql in consultas)


def test_la_carga_pide_lo_mismo_a_la_base_con_3_proveedores_que_con_300(g, otra):
    pocos = [{**CEMENTO, "cantidad": i + 1, "proveedor": f"Pocos {i % 3}"} for i in range(300)]
    muchos = [{**CEMENTO, "cantidad": i + 1, "proveedor": f"Muchos {i}"} for i in range(300)]

    _, con_pocos = _cargar(g, pocos)
    cargadas, con_muchos = _cargar(otra, muchos)

    assert len(con_muchos) == len(con_pocos)
    assert _altas(con_pocos, "compras_proveedor") == 1
    assert _altas(con_muchos, "compras_proveedor") == 1
    # Y cada compra queda con el suyo, dado de alta una vez.
    assert [c.proveedor.nombre for c in cargadas] == [f"Muchos {i}" for i in range(300)]
    assert Proveedor.objects.filter(nombre__startswith="Muchos ").count() == 300
    assert Proveedor.objects.filter(nombre__startswith="Pocos ").count() == 3


@pytest.fixture
def con_mas_insumos(monkeypatch):
    """Suma insumos que se compran al catálogo de una obra sin publicarle otro presupuesto: los
    crea y los agrega a los que la carga lee de la explosión. `con_mas_insumos(g, "A", 3)` da
    A-000, A-001 y A-002, en PZA."""
    de_mas: dict[int, list[Insumo]] = {}
    de = previas.Catalogo.de.__func__

    def con_los_de_mas(cls, obra):
        leido = de(cls, obra)
        insumos = [*leido.insumos, *de_mas.get(obra.pk, [])]
        return cls(insumos, leido.otras_claves, leido.unidades, leido.partidas)

    monkeypatch.setattr(previas.Catalogo, "de", classmethod(con_los_de_mas))

    def agregar(g, prefijo: str, cuantos: int) -> list[Insumo]:
        modelo = g.insumo("MAT-CEM")
        de_mas[g.obra.pk] = Insumo.objects.bulk_create(
            Insumo(
                obra=g.obra,
                clave=f"{prefijo}-{i:03d}",
                descripcion=f"Insumo {i}",
                unidad="PZA",
                tipo=modelo.tipo,
                naturaleza=modelo.naturaleza,
                costo=1,
            )
            for i in range(cuantos)
        )
        return de_mas[g.obra.pk]

    return agregar


def test_la_carga_pide_lo_mismo_a_la_base_con_una_unidad_nueva_en_3_claves_que_en_300(
    g, otra, con_mas_insumos
):
    con_mas_insumos(g, "A", 3)
    con_mas_insumos(otra, "B", 300)

    def en(prefijo: str, claves: int, unidad: str) -> list[dict]:
        return [
            {
                **CEMENTO,
                "clave": f"{prefijo}-{i % claves:03d}",
                "cantidad": i + 1,
                "unidad": unidad,
                "factor": 2 + i % claves,  # cada clave, el suyo
            }
            for i in range(300)
        ]

    _, en_pocas = _cargar(g, en("A", 3, "Caja"))
    cargadas, en_muchas = _cargar(otra, en("B", 300, "Tarima"))

    assert len(en_muchas) == len(en_pocas)
    for tabla in ("nombredeunidad", "unidaddecompra", "cambiodeunidaddecompra"):
        assert _altas(en_pocas, f"almacen_{tabla}") == 1, tabla
        assert _altas(en_muchas, f"almacen_{tabla}") == 1, tabla
    # Cada clave queda con su unidad, con su factor y su renglón del historial.
    assert [(c.unidad, c.factor, c.cantidad_en_opus) for c in cargadas] == [
        ("Tarima", 2 + i, (i + 1) * (2 + i)) for i in range(300)
    ]
    tarimas = UnidadDeCompra.objects.filter(del_catalogo__nombre="Tarima").order_by("pk")
    assert [(u.clave, u.factor) for u in tarimas] == [(f"B-{i:03d}", 2 + i) for i in range(300)]
    assert CambioDeUnidadDeCompra.objects.filter(unidad__in=tarimas).count() == 300
    assert UnidadDeCompra.objects.filter(del_catalogo__nombre="Caja").count() == 3


def test_la_carga_deja_los_proveedores_y_las_unidades_como_al_darlos_de_alta_fila_por_fila(g):
    admin = crear_administrador()
    aceros = proveedores.dar_de_alta(admin, "Aceros del Sur", correo="ventas@aceros.test")
    validado = proveedores.dar_de_alta(admin, "Cementos Validados", rfc="CVA010101AA1")
    proveedores.validar(admin, validado)
    costal = unidades.definir(admin, g.insumo("MAT-CEM"), "Costal", D("0.5"))
    filas = [
        {**CEMENTO, "proveedor": "ACEROS  DEL SUR", "unidad": "Saco", "factor": 2},
        {**ARENA, "proveedor": "Nuevo Uno", "unidad": "SACO.", "factor": 0.5},
        {**CEMENTO, "proveedor": "NUEVO  UNO", "unidad": "saco"},
        {**ARENA, "proveedor": "cementos validados", "unidad": "costal", "factor": 0.04},
        {**CEMENTO, "proveedor": "Otro Más", "unidad": "costal"},
        {**ARENA, "unidad": "hora", "factor": 3},  # la de Opus de otro insumo, nueva en la tabla
    ]

    cargadas, _ = _cargar(g, filas)

    # El que ya existe se usa como está; el nuevo, como lo escribió la primera fila que lo trae.
    assert [c.proveedor and c.proveedor.nombre for c in cargadas] == [
        "Aceros del Sur",
        "Nuevo Uno",
        "Nuevo Uno",
        "Cementos Validados",
        "Otro Más",
        None,
    ]
    assert [
        (p.nombre, p.correo, p.rfc, p.dado_de_alta_por, p.validado)
        for p in Proveedor.objects.order_by("pk")
    ] == [
        ("Aceros del Sur", "ventas@aceros.test", "", admin, False),
        ("Cementos Validados", "", "CVA010101AA1", admin, True),
        ("Nuevo Uno", "", "", g.compras, False),
        ("Otro Más", "", "", g.compras, False),
    ]
    assert (cargadas[0].proveedor, cargadas[3].proveedor) == (aceros, validado)
    # Las unidades, de su clave y con el nombre del catálogo; la que ya existía, tal cual.
    assert [(c.unidad, c.factor, c.unidad_de_compra == costal) for c in cargadas] == [
        ("Saco", 2, False),
        ("Saco", 0.5, False),
        ("Saco", 2, False),
        ("Costal", D("0.04"), False),
        ("Costal", 0.5, True),
        ("hora", 3, False),
    ]
    nuevas = UnidadDeCompra.objects.exclude(pk=costal.pk).order_by("pk")
    assert [(str(u), u.clave, u.obra, u.dada_de_alta_por, u.revisada) for u in nuevas] == [
        ("1 Saco = 2 bulto", "MAT-CEM", g.obra, g.compras, False),
        ("1 Saco = 0.5 m3", "MAT-ARE", g.obra, g.compras, False),
        ("1 Costal = 0.04 m3", "MAT-ARE", g.obra, g.compras, False),
        ("1 hora = 3 m3", "MAT-ARE", g.obra, g.compras, False),
    ]
    assert [
        (c.descripcion, c.factor, c.quien, c.obra)
        for c in CambioDeUnidadDeCompra.objects.filter(unidad__in=nuevas).order_by("pk")
    ] == [
        ("Dio de alta 1 Saco = 2 bulto.", 2, g.compras, g.obra),
        ("Dio de alta 1 Saco = 0.5 m3.", 0.5, g.compras, g.obra),
        ("Dio de alta 1 Costal = 0.04 m3.", D("0.04"), g.compras, g.obra),
        ("Dio de alta 1 hora = 3 m3.", 3, g.compras, g.obra),
    ]
    # El nombre nuevo entra al catálogo sin revisar; el que es unidad de Opus, ya revisado.
    assert [
        (n.nombre, n.revisado)
        for n in NombreDeUnidad.objects.filter(normalizado__in=["SACO", "HORA"]).order_by("pk")
    ] == [("Saco", False), ("hora", True)]
