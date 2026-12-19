"""Los proveedores de una carga (`proveedores.obtener_o_dar_de_alta_varios`): los que nombra un
archivo se buscan de una vez y los que faltan se dan de alta juntos. Queda lo que dejaría
`obtener_o_dar_de_alta` con cada nombre, en su orden, y a la base se le pide lo mismo sean los que
sean (la cuenta es de consultas, no de tiempo)."""

import pytest
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext

from compras import proveedores
from compras.models import Proveedor
from obras.tests.utiles import crear_administrador, crear_usuario

pytestmark = pytest.mark.django_db

# Como los trae una columna «Proveedor»: repetidos, con otras mayúsculas y con espacios de más.
NOMBRES = [
    "Aceros del Sur",  # ya existe
    "Nuevo Uno",
    "ACEROS DEL SUR",
    "  aceros   del sur ",
    "NUEVO UNO",
    "Ñandú Ávila",
    "nuevo  uno",
    "ñandú ávila",
    "cementos validados",  # ya existe, validado
    "Straße",
    "STRASSE",
    "P" * 200,  # lo más que lleva el nombre
    "Nuevo Uno",
]


@pytest.fixture
def compras():
    return crear_usuario("compras")


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def ya_existen(admin):
    aceros = proveedores.dar_de_alta(admin, "Aceros del Sur", correo="ventas@aceros.test")
    validado = proveedores.dar_de_alta(admin, "Cementos Validados", rfc="CVA010101AA1")
    proveedores.validar(admin, validado)
    return aceros, validado


def _como_quedan() -> list[tuple]:
    return [
        (p.nombre, p.correo, p.rfc, p.dado_de_alta_por.username, p.validado)
        for p in Proveedor.objects.order_by("pk")
    ]


def test_queda_lo_mismo_que_al_darlos_de_alta_uno_por_uno(compras, ya_existen):
    with transaction.atomic():
        uno_por_uno = [proveedores.obtener_o_dar_de_alta(compras, n).nombre for n in NOMBRES]
        dejaria = _como_quedan()
        transaction.set_rollback(True)
    assert Proveedor.objects.count() == 2  # lo de uno por uno se deshizo

    juntos = proveedores.obtener_o_dar_de_alta_varios(compras, NOMBRES)

    assert [juntos[n].nombre for n in NOMBRES] == uno_por_uno
    assert _como_quedan() == dejaria
    assert Proveedor.objects.count() > 2


def test_el_que_existe_se_usa_como_esta_y_el_que_falta_se_da_de_alta_como_se_escribio_primero(
    compras, admin, ya_existen
):
    aceros, validado = ya_existen
    nombres = ["nuevo  UNO", "ACEROS DEL SUR", "Nuevo Uno", " cementos  validados", "Otro Más"]

    juntos = proveedores.obtener_o_dar_de_alta_varios(compras, nombres)

    assert list(juntos) == nombres
    nuevo, otro = Proveedor.objects.exclude(pk__in=[aceros.pk, validado.pk]).order_by("pk")
    assert [juntos[n] for n in nombres] == [nuevo, aceros, nuevo, validado, otro]
    assert _como_quedan() == [
        ("Aceros del Sur", "ventas@aceros.test", "", "admin", False),
        ("Cementos Validados", "", "CVA010101AA1", "admin", True),
        ("nuevo UNO", "", "", "compras", False),
        ("Otro Más", "", "", "compras", False),
    ]
    assert nuevo.dado_de_alta_en is not None


def _consultas(quien, nombres) -> list[str]:
    with CaptureQueriesContext(connection) as consultas:
        proveedores.obtener_o_dar_de_alta_varios(quien, nombres)
    return [c["sql"] for c in consultas.captured_queries]


def test_a_la_base_se_le_pide_lo_mismo_con_3_nombres_que_con_300(compras, ya_existen):
    pocos = ["Aceros del Sur", *[f"Pocos {i}" for i in range(2)]]
    muchos = ["ACEROS DEL SUR", *[f"Muchos {i}" for i in range(299)]]

    con_pocos, con_muchos = _consultas(compras, pocos), _consultas(compras, muchos)

    assert len(con_muchos) == len(con_pocos)
    assert sum('INSERT INTO "compras_proveedor"' in sql for sql in con_muchos) == 1
    assert Proveedor.objects.count() == 2 + 2 + 299
    # Con todos dados de alta ya no hay alta, y sin nombres no se pregunta nada.
    assert not [sql for sql in _consultas(compras, muchos) if "INSERT" in sql]
    assert [sql for sql in _consultas(compras, []) if "SAVEPOINT" not in sql] == []


def test_un_nombre_vacio_rechaza_la_carga_y_no_da_de_alta_ninguno(compras):
    with pytest.raises(proveedores.ProveedorRechazado, match=r"Escribe el nombre del proveedor\."):
        proveedores.obtener_o_dar_de_alta_varios(compras, ["Nuevo Uno", "   "])

    assert not Proveedor.objects.exists()
    # Sin el vacío sí se da de alta.
    assert list(proveedores.obtener_o_dar_de_alta_varios(compras, ["Nuevo Uno"])) == ["Nuevo Uno"]
    assert Proveedor.objects.get().nombre == "Nuevo Uno"
