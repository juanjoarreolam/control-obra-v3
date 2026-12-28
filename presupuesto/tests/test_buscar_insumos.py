"""La búsqueda de insumo de las capturas (`presupuesto.buscar_insumos.que_casan`): todas las
palabras, en cualquier orden, en la descripción o en la clave, sin distinguir acentos ni
mayúsculas."""

import pytest

from obras.tests.utiles import crear_obra
from presupuesto.buscar_insumos import que_casan
from presupuesto.models import Insumo, TipoRecurso

pytestmark = pytest.mark.django_db

DE_LA_OBRA = {
    "MAT-VAR-38": 'Varilla corrugada de 3/8"',
    "MAT-VAR-12": 'Varilla corrugada de 1/2"',
    "MAT-LAM": "LÁMINA PINTRO CAÑUELA Núm. 26",
    "MAT-TUB": "Tubo de 3/8 al 100%",
    "ACC_8": "Codo a 90 grados",
}


@pytest.fixture
def insumos():
    obra = crear_obra()
    for clave, descripcion in DE_LA_OBRA.items():
        Insumo.objects.create(
            obra=obra,
            clave=clave,
            descripcion=descripcion,
            unidad="pza",
            tipo=TipoRecurso.MATERIAL,
            costo=10,
        )
    return Insumo.objects.filter(obra=obra)


@pytest.mark.parametrize(
    ("buscado", "claves"),
    [
        ("varilla 3/8", {"MAT-VAR-38"}),
        ("3/8 varilla", {"MAT-VAR-38"}),
        ("  VARÍLLA   3/8 ", {"MAT-VAR-38"}),
        ("varilla", {"MAT-VAR-38", "MAT-VAR-12"}),
        ("3/8", {"MAT-VAR-38", "MAT-TUB"}),
        ("lamina canuela", {"MAT-LAM"}),
        ("numero 26", set()),
        ("num 26", {"MAT-LAM"}),
        ("mat-var 1/2", {"MAT-VAR-12"}),  # la clave y la descripción, cada una con su palabra
        ("varilla tubo", set()),
        ("100%", {"MAT-TUB"}),  # «%» y «_» son letras como las demás
        ("%", {"MAT-TUB"}),
        ("_", {"ACC_8"}),
        ("", set(DE_LA_OBRA)),
        ("   ", set(DE_LA_OBRA)),
    ],
)
def test_casa_el_insumo_que_trae_todas_las_palabras(insumos, buscado, claves):
    assert {i.clave for i in que_casan(insumos, buscado)} == claves
