"""Al publicar un presupuesto en una obra que comparte almacén, las claves de los insumos que se
almacenan se comparan con las de las demás obras de ese almacén (spec #210, ticket #218): otra
unidad de Opus es un conflicto que solo se resuelve conservando la del almacén, y otra descripción,
un aviso."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import unidades
from obras.tests.utiles import crear_administrador, crear_obra
from presupuesto.models import Insumo, Version
from presupuesto.publicacion import PublicacionRechazada, publicar, revisar, subir
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import archivo_sintetico, de_otro_archivo
from tests.almacen_compartido import comparten
from tests.elementos import elemento, elementos

pytestmark = pytest.mark.django_db

EN_BULTO = "almacen:bulto"
EN_SACO = {"MAT-CEM": {"UnidadMedida": "saco"}}
# La clave del cemento, como mano de obra: no se almacena.
EN_JORNALES = {
    "MAT-CEM": {
        "TipoRecurso": 2,
        "UnidadMedida": "JOR",
        "Descripcion": "Oficial",
        "CostoUnitario": D("650"),
    }
}


def _recursos(cambios: dict[str, dict] | None = None) -> list[dict]:
    """Los del sintético (el cemento en bulto a $200.00) con varilla en TON a $20,000.00 en lugar
    de la arena, y con los campos de cada clave de `cambios` cambiados."""
    recursos = opus_sintetico.recursos()
    for recurso in recursos:
        if recurso["Clave"] == "MAT-ARE":
            recurso.update(
                Clave="MAT-VAR",
                Descripcion="Varilla 3/8",
                UnidadMedida="TON",
                CostoUnitario=D("20000"),
            )
        recurso.update((cambios or {}).get(recurso["Clave"], {}))
    return recursos


class Mundo:
    def __init__(self):
        self.ines = crear_administrador("ines")
        self.uno, self.dos, self.fresnos = (
            crear_obra(n) for n in ("Cumbres Etapa 1", "Cumbres Etapa 2", "Los Fresnos")
        )
        comparten(self.dos, con=self.uno)
        self.publica(self.uno)

    def sube(self, obra, cambios=None, *, archivo=archivo_sintetico):
        return subir(self.ines, obra, "x.json.gz", archivo(recursos=_recursos(cambios)))

    def publica(self, obra, cambios=None, *, archivo=archivo_sintetico, **opciones):
        return publicar(self.ines, self.sube(obra, cambios, archivo=archivo), **opciones).version


@pytest.fixture
def m():
    return Mundo()


@pytest.fixture
def pantalla(m, client):
    """La página de la revisión de ese archivo, que abre la administradora."""
    client.force_login(m.ines)

    def abrir(archivo) -> str:
        return client.get(_url(archivo)).text

    return abrir


@pytest.fixture
def manda(m, client):
    """Publica ese archivo desde la pantalla, sin lotes."""
    client.force_login(m.ines)

    def mandar(archivo, **resoluciones):
        datos = {f"resolucion-{c.replace('_', '-')}": valor for c, valor in resoluciones.items()}
        return client.post(_url(archivo), {"tipo": "urbanizacion", **datos})

    return mandar


def _url(archivo) -> str:
    return reverse("presupuesto:revisar", args=[archivo.pk])


def _ficha(obra, clave="MAT-CEM") -> Insumo:
    return Insumo.objects.get(obra=obra, clave=clave)


def _opciones(pagina: str, clave: str) -> list[str]:
    """Lo que manda cada opción de la clave en el formulario de publicar."""
    formulario = elemento(pagina, "[data-publicar]")
    return re.findall(rf'name="resolucion-{clave}" value="([^"]*)"', formulario)


# --- Otra unidad ------------------------------------------------------------------------------


def test_otra_unidad_que_la_del_almacen_solo_ofrece_conservarla(m, manda, pantalla):
    archivo = m.sube(m.dos, EN_SACO)

    pagina = pantalla(archivo)

    fila = elemento(pagina, "[data-conflicto=MAT-CEM]")
    assert "(bulto)" in fila and "Cumbres Etapa 1" in fila and "(saco)" in fila
    assert _opciones(pagina, "MAT-CEM") == [EN_BULTO]
    formulario = elemento(pagina, "[data-publicar]")
    assert "Conservar la del almacén (bulto)" in formulario
    assert "Tomar la de este archivo" not in formulario

    rechazo = elemento(manda(archivo).text, "[data-publicar]")
    assert "Falta decidir la unidad y descripción de: MAT-CEM." in rechazo
    assert not Version.objects.filter(presupuesto__obra=m.dos).exists()

    assert manda(archivo, MAT_CEM=EN_BULTO).status_code == 302
    assert _ficha(m.dos).unidad == "bulto"
    # Control: lo demás entra como lo trae el archivo.
    assert _ficha(m.dos, "MAT-VAR").unidad == "TON"


def test_tomar_la_del_archivo_se_rechaza_aunque_llegue(m, manda):
    archivo = m.sube(m.dos, EN_SACO)

    for otra in ("archivo", "obra", "almacen", "almacen:saco"):
        assert manda(archivo, MAT_CEM=otra).status_code == 200
        with pytest.raises(PublicacionRechazada, match=r"Falta decidir.*MAT-CEM"):
            publicar(m.ines, archivo, resoluciones={"MAT-CEM": otra})

    assert not Version.objects.filter(presupuesto__obra=m.dos).exists()
    assert manda(archivo, MAT_CEM=EN_BULTO).status_code == 302  # control


def test_la_revision_ensena_las_dos_unidades_con_sus_costos(m, pantalla):
    kilos = {"MAT-VAR": {"UnidadMedida": "KG", "CostoUnitario": D("20")}}

    pagina = pantalla(m.sube(m.dos, kilos))

    fila = elemento(pagina, "[data-conflicto=MAT-VAR]")
    assert "$20,000.00 / TON" in elemento(fila, "[data-costo-del-almacen]")
    assert "$20.00 / KG" in elemento(fila, "[data-costo-del-archivo]")
    aviso = elemento(pagina, "[data-aviso-de-medida-del-almacen]")
    assert "misma medida con otro nombre (bulto y saco)" in aviso
    assert "corrígelo en Opus" in aviso
    # Solo la varilla, y nada en la sección de los conflictos de la obra.
    assert len(elementos(pagina, "[data-conflicto]")) == 1
    assert elementos(pagina, "[data-conflictos]") == []


def test_si_el_almacen_cambio_de_unidad_mientras_se_decidia_hay_que_decidir_otra_vez(m, manda):
    """Se eligió conservar «bulto» y Etapa 1, la única que tiene la clave, la pasó a «costal»:
    conservar ya no es lo que se eligió."""
    archivo = m.sube(m.dos, EN_SACO)
    m.publica(m.uno, {"MAT-CEM": {"UnidadMedida": "costal"}})

    pagina = manda(archivo, MAT_CEM=EN_BULTO)

    assert pagina.status_code == 200
    assert _opciones(pagina.text, "MAT-CEM") == ["almacen:costal"]
    assert manda(archivo, MAT_CEM="almacen:costal").status_code == 302
    assert _ficha(m.dos).unidad == "costal"


def test_al_conservar_la_unidad_lo_demas_entra_como_lo_trae_el_archivo(m):
    cambios = {
        "MAT-CEM": {
            "UnidadMedida": "saco",
            "CostoUnitario": D("210"),
            "Descripcion": "Cemento blanco",
        }
    }

    version = m.publica(m.dos, cambios, resoluciones={"MAT-CEM": EN_BULTO})

    ficha = _ficha(m.dos)
    assert (ficha.unidad, ficha.costo, ficha.descripcion) == ("bulto", D("210"), "Cemento blanco")
    assert version.resoluciones == {"MAT-CEM": EN_BULTO}
    de_uno = _ficha(m.uno)
    assert (de_uno.unidad, de_uno.costo, de_uno.descripcion) == ("bulto", D("200"), "Cemento gris")


# --- Lo que no es conflicto -------------------------------------------------------------------


@pytest.mark.parametrize("cambios", [None, {"MAT-VAR": {"UnidadMedida": "Ton."}}])
def test_la_misma_unidad_escrita_de_otra_forma_no_sale(m, pantalla, cambios):
    archivo = m.sube(m.dos, cambios)

    pagina = pantalla(archivo)

    assert elementos(pagina, "[data-conflicto]") == []
    assert elementos(pagina, "[data-otra-descripcion]") == []
    publicar(m.ines, archivo)
    assert _ficha(m.dos, "MAT-VAR").unidad == ("Ton." if cambios else "TON")


def test_un_insumo_que_no_se_almacena_no_sale(m, pantalla):
    m.publica(m.uno, {"MO-ALB": {"UnidadMedida": "JOR"}})
    en_horas = {"MO-ALB": {"UnidadMedida": "HR", "Descripcion": "Oficial albañil"}}
    archivo = m.sube(m.dos, {**en_horas, **EN_SACO})

    revision = revisar(archivo)

    assert [c.clave for c in revision.conflictos] == ["MAT-CEM"]  # control: el que sí se almacena
    assert revision.otras_descripciones == []
    pagina = pantalla(archivo)
    assert "MO-ALB" not in pagina
    publicar(m.ines, archivo, resoluciones={"MAT-CEM": EN_BULTO})
    assert _ficha(m.dos, "MO-ALB").unidad == "HR"


def test_la_ficha_que_no_se_almacena_en_la_otra_obra_no_cuenta(m):
    """La clave que en Etapa 1 es mano de obra no tiene existencia que cuidar en el almacén."""
    m.publica(m.uno, {"MAT-VAR": {"TipoRecurso": 2, "UnidadMedida": "jor"}})
    assert _ficha(m.uno, "MAT-VAR").tipo == 2

    revision = revisar(m.sube(m.dos, EN_SACO))

    assert [c.clave for c in revision.conflictos] == ["MAT-CEM"]


def test_lo_que_el_archivo_no_trae_para_almacenar_no_se_compara(m):
    """La varilla de Etapa 1 es material; con esa clave, el archivo de Etapa 2 trae mano de obra."""
    cambios = {"TipoRecurso": 2, "UnidadMedida": "jor", "Descripcion": "Fierrero"}

    revision = revisar(m.sube(m.dos, {"MAT-VAR": cambios, **EN_SACO}))

    assert [c.clave for c in revision.conflictos] == ["MAT-CEM"]
    assert revision.otras_descripciones == []


def test_las_obras_de_otro_almacen_no_cuentan(m):
    en_kilos = {"MAT-CEM": {"UnidadMedida": "KG", "Descripcion": "Cemento a granel"}}
    m.publica(m.fresnos, en_kilos)
    archivo = m.sube(m.dos)

    revision = revisar(archivo)

    assert (revision.conflictos, revision.otras_descripciones) == ([], [])
    publicar(m.ines, archivo)
    # Control: en el mismo almacén, sí.
    comparten(m.fresnos, con=crear_obra("Torre Arce"))
    assert revisar(m.sube(m.dos)).conflictos == []
    [conflicto] = revisar(m.sube(m.dos, {"MAT-CEM": {"UnidadMedida": "KG"}})).conflictos
    assert conflicto.insumo.obra == m.uno


# --- Otra descripción -------------------------------------------------------------------------


def test_otra_descripcion_se_avisa_y_se_puede_publicar(m, manda, pantalla):
    archivo = m.sube(m.dos, {"MAT-CEM": {"Descripcion": "Cemento blanco"}})

    pagina = pantalla(archivo)

    fila = elemento(pagina, "[data-otra-descripcion]")
    en_el_almacen = elemento(fila, "[data-en-el-almacen]")
    assert "Cemento gris" in en_el_almacen and "Cumbres Etapa 1" in en_el_almacen
    en_el_archivo = elemento(fila, "[data-en-el-archivo]")
    assert "Cemento blanco" in en_el_archivo and "Cumbres Etapa 2" in en_el_archivo
    assert "No impide publicar" in elemento(pagina, "[data-otras-descripciones]")
    assert elementos(pagina, "[data-conflicto]") == []
    assert _opciones(pagina, "MAT-CEM") == []

    assert manda(archivo).status_code == 302
    assert _ficha(m.dos).descripcion == "Cemento blanco"
    assert _ficha(m.uno).descripcion == "Cemento gris"


def test_el_aviso_junta_las_obras_que_dicen_lo_mismo(m):
    tres, cuatro = crear_obra("Cumbres Etapa 3"), crear_obra("Cumbres Etapa 4")
    for obra in (tres, cuatro):
        comparten(obra, con=m.uno)
    m.publica(tres)
    m.publica(cuatro, {"MAT-CEM": {"Descripcion": "Cemento  30R "}})

    [aviso] = revisar(
        m.sube(m.dos, {"MAT-CEM": {"Descripcion": "Cemento blanco"}})
    ).otras_descripciones

    assert (aviso.clave, aviso.descripcion) == ("MAT-CEM", "Cemento blanco")
    assert aviso.en_el_almacen == {
        "Cemento gris": ["Cumbres Etapa 1", "Cumbres Etapa 3"],
        "Cemento 30R": ["Cumbres Etapa 4"],
    }
    # Los espacios de más no la hacen otra, ni los del almacén ni los del archivo: contra Etapa 4 no
    # avisa, contra las demás sí.
    for descripcion in ("Cemento 30R", " Cemento   30R"):
        [aviso] = revisar(
            m.sube(m.dos, {"MAT-CEM": {"Descripcion": descripcion}})
        ).otras_descripciones
        assert aviso.descripcion == "Cemento 30R"
        assert aviso.en_el_almacen == {"Cemento gris": ["Cumbres Etapa 1", "Cumbres Etapa 3"]}


# --- La obra que ya estaba, y el choque dentro de la obra ---------------------------------------


def test_la_version_nueva_de_la_obra_que_ya_estaba_choca_igual(m, manda, pantalla):
    m.publica(m.dos)
    archivo = m.sube(m.uno, EN_SACO)

    pagina = pantalla(archivo)

    fila = elemento(pagina, "[data-conflicto=MAT-CEM]")
    assert "(bulto)" in fila and "Cumbres Etapa 2" in fila and "(saco)" in fila
    assert _opciones(pagina, "MAT-CEM") == [EN_BULTO]
    with pytest.raises(PublicacionRechazada, match="MAT-CEM"):
        publicar(m.ines, archivo)
    assert manda(archivo, MAT_CEM=EN_BULTO).status_code == 302
    assert _ficha(m.uno).unidad == "bulto"
    assert Version.objects.filter(presupuesto__obra=m.uno).count() == 2


def test_sin_choque_dentro_de_la_obra_la_descripcion_sale_del_archivo(m, manda, pantalla):
    """Etapa 1 cambia en Opus la unidad y la descripción, y ningún otro presupuesto suyo usa la
    clave: solo la unidad la manda el almacén."""
    m.publica(m.dos)
    cambios = {"MAT-CEM": {"UnidadMedida": "saco", "Descripcion": "Cemento blanco"}}
    archivo = m.sube(m.uno, cambios)

    fila = elemento(pantalla(archivo), "[data-conflicto=MAT-CEM]")
    assert elementos(fila, "[data-conserva-su-descripcion]") == []
    assert manda(archivo, MAT_CEM=EN_BULTO).status_code == 302

    assert (_ficha(m.uno).unidad, _ficha(m.uno).descripcion) == ("bulto", "Cemento blanco")


def test_si_choca_tambien_dentro_de_la_obra_manda_el_almacen(m, pantalla):
    m.publica(m.dos)
    archivo = m.sube(m.dos, EN_SACO, archivo=de_otro_archivo)

    pagina = pantalla(archivo)

    assert _opciones(pagina, "MAT-CEM") == [EN_BULTO]
    assert len(elementos(pagina, "[data-conflicto]")) == 1
    assert "Cumbres Etapa 1" in elemento(pagina, "[data-conflicto=MAT-CEM]")
    with pytest.raises(PublicacionRechazada, match="MAT-CEM"):
        publicar(m.ines, archivo, resoluciones={"MAT-CEM": "archivo"})


def test_sin_compartir_el_choque_entre_sus_presupuestos_ofrece_las_dos_como_hoy(m, pantalla):
    m.publica(m.fresnos)
    archivo = m.sube(m.fresnos, EN_SACO, archivo=de_otro_archivo)

    pagina = pantalla(archivo)

    assert _opciones(pagina, "MAT-CEM") == ["obra", "archivo"]
    formulario = elemento(pagina, "[data-publicar]")
    assert "Conservar la de la obra" in formulario and "Tomar la de este archivo" in formulario
    assert elementos(pagina, "[data-conflictos-del-almacen]") == []
    publicar(m.ines, archivo, resoluciones={"MAT-CEM": "archivo"})
    assert _ficha(m.fresnos).unidad == "saco"


def test_si_choca_tambien_dentro_de_la_obra_conserva_la_descripcion_que_ya_tiene(m, pantalla):
    """Conservar la de la obra conserva su descripción: aquí también, porque su otro presupuesto
    usa la clave y tomar la del archivo no se ofrece."""
    m.publica(m.dos, {"MAT-CEM": {"Descripcion": "Cemento CPC 30R"}})
    cambios = {"MAT-CEM": {"UnidadMedida": "saco", "Descripcion": "Cemento blanco"}}
    archivo = m.sube(m.dos, cambios, archivo=de_otro_archivo)

    fila = elemento(pantalla(archivo), "[data-conflicto=MAT-CEM]")
    assert "Cemento CPC 30R" in elemento(fila, "[data-conserva-su-descripcion]")

    publicar(m.ines, archivo, resoluciones={"MAT-CEM": EN_BULTO})
    assert (_ficha(m.dos).unidad, _ficha(m.dos).descripcion) == ("bulto", "Cemento CPC 30R")


def test_un_conflicto_de_la_obra_y_uno_del_almacen_salen_cada_uno_en_su_seccion(m, pantalla):
    m.publica(m.dos)
    cambios = {**EN_SACO, "MAT-VAR": {"Descripcion": "Varilla corrugada"}}
    archivo = m.sube(m.dos, cambios, archivo=de_otro_archivo)

    pagina = pantalla(archivo)

    assert "MAT-CEM" in elemento(pagina, "[data-conflictos-del-almacen]")
    de_la_obra = elemento(pagina, "[data-conflictos]")
    assert "MAT-VAR" in de_la_obra and "MAT-CEM" not in de_la_obra
    assert elementos(pagina, "[data-aviso-de-medida]") == []  # la varilla no cambia de unidad
    assert _opciones(pagina, "MAT-VAR") == ["obra", "archivo"]


# --- Lo que la obra no almacenaba y el archivo trae como material -------------------------------


@pytest.mark.parametrize("choca_por", ["otro-presupuesto", "historia"])
def test_lo_que_la_obra_no_almacenaba_solo_ofrece_tomar_la_del_archivo(
    m, manda, pantalla, choca_por
):
    """En Etapa 2 la clave es mano de obra en JOR, de su otro presupuesto o con una unidad de
    compra, y el archivo la trae en «bulto», como el almacén: conservar dejaría material en JOR."""
    m.publica(m.dos, EN_JORNALES)
    if choca_por == "historia":
        unidades.definir(m.ines, _ficha(m.dos), "SEMANA", D("6"))
    otro = de_otro_archivo if choca_por == "otro-presupuesto" else archivo_sintetico
    archivo = m.sube(m.dos, archivo=otro)

    pagina = pantalla(archivo)

    fila = elemento(elemento(pagina, "[data-conflictos]"), "[data-conflicto=MAT-CEM]")
    assert "(JOR)" in fila and "(bulto)" in fila
    assert "Solo puedes tomar la del archivo" in elemento(fila, "[data-solo-la-del-archivo]")
    assert _opciones(pagina, "MAT-CEM") == ["archivo"]
    for otra in ("obra", "almacen:JOR", EN_BULTO):
        assert manda(archivo, MAT_CEM=otra).status_code == 200
        with pytest.raises(PublicacionRechazada, match=r"Falta decidir.*MAT-CEM"):
            publicar(m.ines, archivo, resoluciones={"MAT-CEM": otra})
    assert (_ficha(m.dos).tipo, _ficha(m.dos).unidad) == (2, "JOR")

    assert manda(archivo, MAT_CEM="archivo").status_code == 302
    ficha = _ficha(m.dos)
    assert (ficha.tipo, ficha.unidad, ficha.descripcion) == (1, "bulto", "Cemento gris")


@pytest.mark.parametrize(
    "en_la_obra",
    [{"TipoRecurso": 2, "UnidadMedida": "Bulto."}, {"TipoRecurso": 3, "UnidadMedida": "(%)mo"}],
    ids=["en-la-unidad-del-almacen", "en-porcentaje"],
)
def test_si_conservar_no_deja_un_material_en_otra_unidad_ofrece_las_dos(m, pantalla, en_la_obra):
    """Conservar «Bulto.» es la unidad del almacén, y lo que va en porcentaje no se almacena.
    Control: la varilla, que en Etapa 2 era mano de obra en JOR, en la misma pantalla."""
    en_jornales = {"TipoRecurso": 2, "UnidadMedida": "JOR"}
    m.publica(m.dos, {"MAT-CEM": en_la_obra, "MAT-VAR": en_jornales})
    archivo = m.sube(m.dos, archivo=de_otro_archivo)

    pagina = pantalla(archivo)

    assert _opciones(pagina, "MAT-CEM") == ["obra", "archivo"]
    fila = elemento(pagina, "[data-conflicto=MAT-CEM]")
    assert elementos(fila, "[data-solo-la-del-archivo]") == []
    assert _opciones(pagina, "MAT-VAR") == ["archivo"]
    publicar(m.ines, archivo, resoluciones={"MAT-CEM": "obra", "MAT-VAR": "archivo"})
    assert _ficha(m.dos).unidad == en_la_obra["UnidadMedida"]
    assert _ficha(m.dos, "MAT-VAR").unidad == "TON"


def test_sin_compartir_lo_que_no_se_almacenaba_ofrece_las_dos_como_hoy(m, pantalla):
    m.publica(m.fresnos, EN_JORNALES)
    archivo = m.sube(m.fresnos, archivo=de_otro_archivo)

    pagina = pantalla(archivo)

    assert _opciones(pagina, "MAT-CEM") == ["obra", "archivo"]
    assert elementos(pagina, "[data-solo-la-del-archivo]") == []
    publicar(m.ines, archivo, resoluciones={"MAT-CEM": "obra"})
    assert _ficha(m.fresnos).unidad == "JOR"
