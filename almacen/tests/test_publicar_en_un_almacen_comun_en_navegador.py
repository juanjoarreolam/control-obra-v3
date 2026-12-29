"""La revisión antes de publicar en una obra que comparte almacén, en Chromium (fixture
`navegador`): cada dato de la celda en su renglón. Lo demás: `test_publicar_en_un_almacen_comun.py`.
"""

import pytest
from django.urls import reverse

from almacen.tests.almacen_comun import compartir
from obras.tests.utiles import crear_administrador, crear_obra
from presupuesto.publicacion import subir
from presupuesto.tests.utiles import de_otro_archivo, publicar_sintetico, recursos_con
from tests.navegador import CELULAR, ESCRITORIO, abrir

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.mark.parametrize("ancho", [CELULAR, ESCRITORIO])
def test_la_obra_de_cada_unidad_y_de_cada_descripcion_va_en_su_renglon(navegador, ancho):
    ines = crear_administrador("ines")
    etapa_1, etapa_2 = crear_obra("Cumbres Etapa 1"), crear_obra("Cumbres Etapa 2")
    compartir(etapa_1, etapa_2)
    publicar_sintetico(etapa_1)
    publicar_sintetico(etapa_2)
    cambios = recursos_con("MAT-CEM", UnidadMedida="saco")
    for recurso in cambios:
        if recurso["Clave"] == "MAT-ARE":
            recurso["Descripcion"] = "Arena de río"
    archivo = subir(ines, etapa_2, "a.json.gz", de_otro_archivo(recursos=cambios))

    pagina = abrir(navegador, ines, reverse("presupuesto:revisar", args=[archivo.pk]), ancho=ancho)

    def renglones(donde: str) -> list[str]:
        return pagina.locator(f"{donde} [data-en-la-obra='{etapa_1.pk}']").inner_text().split("\n")

    assert renglones("[data-conflicto-con-el-almacen]") == [
        "Cemento gris (bulto)",
        "$200.00 / bulto",
        "Cumbres Etapa 1",
    ]
    assert renglones("[data-otra-descripcion]") == ["Arena", "Cumbres Etapa 1"]
