"""Publicar un presupuesto en una obra que comparte almacén compara sus claves con las de las demás
obras de ese almacén (spec #210, ticket #218): otra unidad de Opus es un conflicto que solo se
resuelve conservando la del almacén, y otra descripción se avisa sin detener. La misma regla que
conectar una obra (`almacenes._distintas`). A la vez que otros, en `test_publicar_a_la_vez`."""

from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import almacenes
from almacen.tests.almacen_comun import compartir
from almacen.tests.test_salidas import entra
from obras.tests.utiles import crear_administrador, crear_obra, crear_usuario
from presupuesto import publicacion
from presupuesto.models import Insumo, Presupuesto, TipoRecurso, Version
from presupuesto.publicacion import PublicacionRechazada, publicar, revisar, subir
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    archivo_sintetico,
    de_otro_archivo,
    de_un_tercer_archivo,
    publicar_sintetico,
)
from tests.elementos import elemento, elementos, texto

pytestmark = pytest.mark.django_db

EN_BULTO, EN_SACO = {"UnidadMedida": "bulto"}, {"UnidadMedida": "saco"}
SIN_UNIDAD = {"UnidadMedida": ""}
VARILLA = {"Clave": "MAT-VAR", "Descripcion": "Varilla"}
EN_TON = {**VARILLA, "UnidadMedida": "TON", "CostoUnitario": D("20000.00")}
EN_KG = {**VARILLA, "UnidadMedida": "KG", "CostoUnitario": D("20.00")}
CONSERVAR_EL_BULTO = "almacen:bulto"
DE_MANO_DE_OBRA = {"UnidadMedida": "HR", "TipoRecurso": 2, "Naturaleza": "Mano de Obra"}


def recursos(**cambios) -> dict:
    """Las tablas del sintético con otro cemento, otra varilla (en el lugar de la arena), otro
    albañil u otra herramienta (en (%)mo)."""
    de = {
        "cemento": "MAT-CEM",
        "varilla": "MAT-ARE",
        "albanil": "MO-ALB",
        "herramienta": "HE-MEN",
    }
    filas = {recurso["Clave"]: recurso for recurso in opus_sintetico.recursos()}
    for cual, campos in cambios.items():
        filas[de[cual]].update(campos)
    return {"recursos": list(filas.values())}


def _insumo(obra, clave="MAT-CEM") -> Insumo:
    return Insumo.objects.get(obra=obra, clave=clave)


@pytest.fixture
def ines():
    return crear_administrador("ines")


@pytest.fixture
def cumbres():
    """Etapa 1, con cemento en bulto y varilla en TON, y Etapa 2, sin presupuesto: las surte el
    almacén «Cumbres»."""
    etapa_1, etapa_2 = crear_obra("Cumbres Etapa 1"), crear_obra("Cumbres Etapa 2")
    compartir(etapa_1, etapa_2)
    publicar_sintetico(etapa_1, archivo_sintetico(**recursos(varilla=EN_TON)))
    return etapa_1, etapa_2


@pytest.fixture
def etapa_1(cumbres):
    return cumbres[0]


@pytest.fixture
def etapa_2(cumbres):
    return cumbres[1]


@pytest.fixture
def sube(ines):
    def sube(obra, contenido=None, **cambios):
        contenido = contenido or archivo_sintetico(**recursos(**{"varilla": EN_TON, **cambios}))
        return subir(ines, obra, "archivo.presupuesto.json.gz", contenido)

    return sube


@pytest.fixture
def abre(client, ines):
    client.force_login(ines)
    return lambda archivo: client.get(reverse("presupuesto:revisar", args=[archivo.pk])).text


def _sin_nada_que_decir(pagina: str) -> None:
    """Ni conflicto ni aviso, y la página sí se puede publicar."""
    assert elementos(pagina, "[data-conflictos-con-el-almacen]") == []
    assert elementos(pagina, "[data-conflictos]") == []
    assert elementos(pagina, "[data-otras-descripciones]") == []
    assert 'name="resolucion-' not in elemento(pagina, "[data-publicar]")


# ───── Otra unidad ─────


def test_otra_unidad_que_en_el_almacen_solo_ofrece_conservar_la_del_almacen(
    client, abre, sube, etapa_2
):
    """Etapa 2 todavía no tiene la clave: el conflicto sale igual, y el alta queda en la unidad del
    almacén con lo demás como lo trae el archivo."""
    saco = {**EN_SACO, "Descripcion": "Cemento gris CPC", "CostoUnitario": D("212.50")}
    archivo = sube(etapa_2, cemento=saco)

    pagina = abre(archivo)

    (fila,) = elementos(
        elemento(pagina, "[data-conflictos-con-el-almacen]"), "[data-conflicto-con-el-almacen]"
    )
    assert "MAT-CEM" in fila
    formulario = elemento(pagina, "[data-publicar]")
    assert formulario.count('name="resolucion-MAT-CEM"') == 1
    assert f'value="{CONSERVAR_EL_BULTO}"' in formulario
    assert "Conservar la del almacén (bulto)" in formulario
    assert "Tomar la de este archivo" not in pagina and "Conservar la de la obra" not in pagina

    url = reverse("presupuesto:revisar", args=[archivo.pk])
    urbanizacion = {"tipo": "urbanizacion"}
    rechazada = client.post(url, urbanizacion)
    assert "Falta decidir la unidad de: MAT-CEM." in elemento(rechazada.text, "[data-publicar]")
    assert not Version.objects.filter(presupuesto__obra=etapa_2).exists()

    publicada = client.post(url, {**urbanizacion, "resolucion-MAT-CEM": CONSERVAR_EL_BULTO})
    assert publicada.status_code == 302
    cemento = _insumo(etapa_2)
    assert (cemento.unidad, cemento.descripcion, cemento.costo) == (
        "bulto",
        "Cemento gris CPC",
        D("212.50"),
    )
    version = Version.objects.get(presupuesto__obra=etapa_2)
    assert version.resoluciones == {"MAT-CEM": "almacen:bulto"}


def test_la_revision_ensena_las_dos_unidades_con_sus_costos_y_de_que_obra_son(
    abre, sube, etapa_1, etapa_2
):
    """También con más de una obra en el almacén: cada una con su costo. El cemento de las tres
    coincide: no sale."""
    etapa_3 = crear_obra("Cumbres Etapa 3")
    compartir(etapa_1, etapa_3)
    en_la_3 = {**EN_TON, "UnidadMedida": "Ton.", "CostoUnitario": D("21500.75")}
    publicar_sintetico(etapa_3, archivo_sintetico(**recursos(varilla=en_la_3)))

    pagina = abre(sube(etapa_2, varilla=EN_KG))

    (fila,) = elementos(pagina, "[data-conflicto-con-el-almacen]")
    de_la_1 = texto(elemento(fila, f"[data-en-la-obra={etapa_1.pk}]"))
    assert de_la_1 == "Varilla (TON) $20,000.00 / TON Cumbres Etapa 1"
    de_la_3 = texto(elemento(fila, f"[data-en-la-obra={etapa_3.pk}]"))
    assert de_la_3 == "Varilla (Ton.) $21,500.75 / Ton. Cumbres Etapa 3"
    assert texto(elemento(fila, "[data-costo-del-archivo]")) == "$20.00 / KG"
    assert "Conservar la del almacén (TON)" in elemento(pagina, "[data-publicar]")


@pytest.mark.parametrize("a_mano", ["archivo", "obra", "almacen:saco", "almacen:"])
def test_contra_el_almacen_el_servidor_no_acepta_otra_resolucion(
    client, abre, sube, etapa_2, a_mano
):
    archivo = sube(etapa_2, cemento=EN_SACO)
    with pytest.raises(PublicacionRechazada, match="MAT-CEM"):
        publicar(archivo.subido_por, archivo, resoluciones={"MAT-CEM": a_mano})

    abre(archivo)
    respuesta = client.post(
        reverse("presupuesto:revisar", args=[archivo.pk]),
        {"tipo": "urbanizacion", "resolucion-MAT-CEM": a_mano},
    )

    assert "no es una de las opciones disponibles" in elemento(
        respuesta.text, "#id_resolucion-MAT-CEM_error"
    )
    assert not Presupuesto.objects.filter(obra=etapa_2).exists()
    # Control: la que se ofrece sí publica.
    publicar(archivo.subido_por, archivo, resoluciones={"MAT-CEM": CONSERVAR_EL_BULTO})
    assert _insumo(etapa_2).unidad == "bulto"


def test_la_misma_unidad_escrita_de_otra_forma_no_es_conflicto(abre, sube, etapa_2):
    archivo = sube(etapa_2, varilla={**EN_TON, "UnidadMedida": "Ton."})

    _sin_nada_que_decir(abre(archivo))

    publicar(archivo.subido_por, archivo)
    assert _insumo(etapa_2, "MAT-VAR").unidad == "Ton."


# ───── Qué se compara ─────


def test_un_oficial_en_otra_unidad_no_se_almacena_y_no_choca(abre, sube, etapa_2):
    """En Etapa 1 está en jor. El control: el cemento del mismo archivo sí."""
    oficial = {"UnidadMedida": "HR", "Descripcion": "Oficial albañil"}

    _sin_nada_que_decir(abre(sube(etapa_2, albanil=oficial)))

    pagina = abre(sube(etapa_2, albanil=oficial, cemento=EN_SACO))
    assert elementos(pagina, "[data-conflicto-con-el-almacen=MAT-CEM]")
    assert not elementos(pagina, "[data-conflicto-con-el-almacen=MO-ALB]")


def test_la_clave_que_no_se_almacena_en_ninguna_obra_cuenta_si_ya_se_movio(sube, etapa_1, etapa_2):
    """Como al conectar: el cemento pasó a mano de obra en las dos, pero en el almacén hay."""
    archivo = sube(etapa_2, cemento=DE_MANO_DE_OBRA)
    Insumo.objects.filter(pk=_insumo(etapa_1).pk).update(tipo=TipoRecurso.MANO_DE_OBRA)
    assert revisar(archivo).conflictos == []

    entra(_insumo(etapa_1), "5", crear_usuario("tomas"))

    [conflicto] = revisar(archivo).conflictos
    assert (conflicto.clave, conflicto.unidad_del_almacen) == ("MAT-CEM", "bulto")


def test_la_clave_que_solo_se_almacena_en_la_otra_obra_tambien_choca(sube, etapa_1, etapa_2):
    """El archivo pasa el cemento a mano de obra; en Etapa 1 es material. La salida lo compararía
    con las dos y no lo dejaría salir."""
    archivo = sube(etapa_2, cemento=DE_MANO_DE_OBRA)

    [conflicto] = revisar(archivo).conflictos

    assert (conflicto.clave, list(conflicto.opciones)) == ("MAT-CEM", [CONSERVAR_EL_BULTO])


def test_la_clave_que_solo_se_almacena_en_esta_obra_tambien_choca(abre, sube, etapa_2):
    """En Etapa 1 la herramienta va en porcentaje, que no se compra; en el archivo, por pieza."""
    por_pieza = {"UnidadMedida": "pza", "CostoUnitario": D("35")}

    pagina = abre(sube(etapa_2, herramienta=por_pieza))

    (fila,) = elementos(pagina, "[data-conflicto-con-el-almacen]")
    assert "HE-MEN" in fila
    assert "Conservar la del almacén ((%)mo)" in elemento(pagina, "[data-publicar]")
    # Control: en porcentaje en las dos no se almacena, y otra descripción no se avisa.
    _sin_nada_que_decir(abre(sube(etapa_2, herramienta={"Descripcion": "Herramienta de mano"})))


@pytest.mark.parametrize(
    ("en_la_1", "en_el_archivo", "opcion", "rotulo"),
    [
        (SIN_UNIDAD, EN_BULTO, "almacen:", "Conservar la del almacén (sin unidad)"),
        (EN_BULTO, SIN_UNIDAD, CONSERVAR_EL_BULTO, "Conservar la del almacén (bulto)"),
    ],
)
def test_la_clave_sin_unidad_en_opus_choca_con_la_que_la_tiene(
    client, abre, sube, etapa_1, etapa_2, en_la_1, en_el_archivo, opcion, rotulo
):
    publicar(*_con_quien(sube(etapa_1, cemento=en_la_1)))
    archivo = sube(etapa_2, cemento=en_el_archivo)

    pagina = abre(archivo)

    (fila,) = elementos(pagina, "[data-conflicto-con-el-almacen]")
    assert "(sin unidad)" in texto(fila) and "$200.00 / sin unidad" in texto(fila)
    assert rotulo in elemento(pagina, "[data-publicar]")
    with pytest.raises(PublicacionRechazada, match="MAT-CEM"):
        publicar(*_con_quien(archivo))
    respuesta = client.post(
        reverse("presupuesto:revisar", args=[archivo.pk]),
        {"tipo": "urbanizacion", "resolucion-MAT-CEM": opcion},
    )
    assert respuesta.status_code == 302
    assert _insumo(etapa_2).unidad == en_la_1["UnidadMedida"]


def test_la_clave_de_una_obra_de_otro_almacen_no_cuenta(abre, sube, etapa_2):
    fresnos = crear_obra("Los Fresnos")
    en_kg = {**EN_BULTO, "UnidadMedida": "KG", "Descripcion": "Cemento a granel"}
    publicar_sintetico(fresnos, archivo_sintetico(**recursos(cemento=en_kg)))

    _sin_nada_que_decir(abre(sube(etapa_2)))

    # Control: a una obra que surte el almacén de Los Fresnos sí le sale.
    alameda = crear_obra("Alameda")
    compartir(fresnos, alameda)
    pagina = abre(sube(alameda))
    assert "Conservar la del almacén (KG)" in elemento(pagina, "[data-publicar]")
    assert elementos(pagina, "[data-conflicto-con-el-almacen=MAT-CEM]")


def test_la_unidad_del_almacen_es_la_de_lo_que_ya_se_movio(sube, etapa_1, etapa_2):
    """El cemento de Etapa 1 quedó de antes como mano de obra en HR; el de Etapa 2 entró en bulto.
    Otra versión de Etapa 2 en bulto no choca, y en saco se conserva el bulto, no la HR."""
    publicar(*_con_quien(sube(etapa_2)))
    Insumo.objects.filter(pk=_insumo(etapa_1).pk).update(tipo=TipoRecurso.MANO_DE_OBRA, unidad="HR")
    entra(_insumo(etapa_2), "5", crear_usuario("tomas"))

    assert revisar(sube(etapa_2)).conflictos == []
    [conflicto] = revisar(sube(etapa_2, cemento=EN_SACO)).conflictos
    assert list(conflicto.opciones) == [CONSERVAR_EL_BULTO]


def test_lo_que_ya_se_movio_fija_la_unidad_aunque_ninguna_otra_obra_tenga_la_clave(
    abre, sube, etapa_1, etapa_2
):
    """Etapa 2 ve y saca ese cemento por el almacén común, sin tenerlo en su presupuesto: tomar la
    del archivo cambiaría cómo se lee la existencia de las dos."""
    archivo = sube(etapa_1, cemento=EN_SACO)
    assert revisar(archivo).conflictos == []  # sin moverlo, es una modificación en Opus

    entra(_insumo(etapa_1), "5", crear_usuario("tomas"))

    pagina = abre(archivo)
    (fila,) = elementos(pagina, "[data-conflicto-con-el-almacen]")
    assert [texto(e) for e in elementos(fila, "[data-en-la-obra]")] == [
        "Cemento gris (bulto) $200.00 / bulto Cumbres Etapa 1"
    ]
    assert "Con historia en almacén" in texto(fila)
    formulario = elemento(pagina, "[data-publicar]")
    assert "Conservar la del almacén (bulto)" in formulario
    assert "Tomar la de este archivo" not in formulario


def _con_quien(archivo) -> tuple:
    return archivo.subido_por, archivo


# ───── Otra descripción ─────


def test_otra_descripcion_se_avisa_y_se_puede_publicar(client, abre, sube, etapa_1, etapa_2):
    archivo = sube(etapa_2, cemento={"Descripcion": "Cemento blanco"})

    pagina = abre(archivo)

    (fila,) = elementos(elemento(pagina, "[data-otras-descripciones]"), "[data-otra-descripcion]")
    assert texto(fila) == "MAT-CEM Cemento gris Cumbres Etapa 1 Cemento blanco"
    assert elementos(pagina, "[data-conflictos-con-el-almacen]") == []
    assert elementos(pagina, "[data-conflictos]") == []
    respuesta = client.post(
        reverse("presupuesto:revisar", args=[archivo.pk]), {"tipo": "urbanizacion"}
    )
    assert respuesta.status_code == 302
    assert _insumo(etapa_2).descripcion == "Cemento blanco"
    assert _insumo(etapa_1).descripcion == "Cemento gris"
    assert Version.objects.get(presupuesto__obra=etapa_2).resoluciones == {}


@pytest.mark.parametrize(
    ("en_la_obra", "en_el_archivo", "avisa"),
    [("Cemento gris", "Cemento blanco", False), ("Cemento blanco", "Cemento gris", True)],
)
def test_al_conservar_la_unidad_se_avisa_de_la_descripcion_que_queda(
    abre, sube, etapa_1, etapa_2, en_la_obra, en_el_archivo, avisa
):
    """Etapa 1 dice «Cemento gris». Etapa 2 ya tiene la clave: conservar deja también su
    descripción, no la del archivo, y la revisión lo dice."""
    publicar(*_con_quien(sube(etapa_2, cemento={"Descripcion": en_la_obra})))
    archivo = sube(etapa_2, cemento={**EN_SACO, "Descripcion": en_el_archivo})

    pagina = abre(archivo)

    avisos = [texto(f) for f in elementos(pagina, "[data-otra-descripcion]")]
    assert avisos == (["MAT-CEM Cemento gris Cumbres Etapa 1 Cemento blanco"] if avisa else [])
    (fila,) = elementos(pagina, "[data-conflicto-con-el-almacen]")
    assert texto(elemento(fila, "[data-descripcion-que-queda]")) == (
        f"Esta obra conserva su descripción: {en_la_obra}"
    )
    formulario = texto(elemento(pagina, "[data-publicar]"))
    assert "MAT-CEM: unidad" in formulario and "MAT-CEM: unidad y desc" not in formulario
    publicar(archivo.subido_por, archivo, resoluciones={"MAT-CEM": CONSERVAR_EL_BULTO})
    assert _insumo(etapa_2).descripcion == en_la_obra


def test_el_aviso_de_descripcion_sigue_si_la_publicacion_se_rechaza(client, abre, sube, etapa_2):
    """El POST revisa sin los avisos de las partidas; este sí lo trae la página que vuelve."""
    archivo = sube(etapa_2, cemento={**EN_SACO, "Descripcion": "Cemento blanco"})
    abre(archivo)

    respuesta = client.post(
        reverse("presupuesto:revisar", args=[archivo.pk]), {"tipo": "urbanizacion"}
    )

    assert "Falta decidir" in elemento(respuesta.text, "[data-publicar]")
    assert "Cemento blanco" in elemento(respuesta.text, "[data-otra-descripcion=MAT-CEM]")
    assert elementos(respuesta.text, "[data-conflicto-con-el-almacen=MAT-CEM]")


def test_la_misma_descripcion_con_otras_mayusculas_o_espacios_no_se_avisa(abre, sube, etapa_2):
    """Como al conectar."""
    _sin_nada_que_decir(abre(sube(etapa_2, cemento={"Descripcion": "CEMENTO  gris "})))


def test_el_aviso_nombra_a_cada_obra_que_la_dice_distinta(abre, sube, etapa_1, etapa_2):
    for n, descripcion in ((3, "Cemento gris"), (4, "Cemento Blanco"), (5, "Cemento a granel")):
        otra = crear_obra(f"Cumbres Etapa {n}")
        compartir(etapa_1, otra)
        cambios = recursos(varilla=EN_TON, cemento={"Descripcion": descripcion})
        publicar_sintetico(otra, archivo_sintetico(**cambios))

    pagina = abre(sube(etapa_2, cemento={"Descripcion": "Cemento blanco"}))

    assert [texto(e) for e in elementos(pagina, "[data-en-la-obra]")] == [
        "Cemento gris Cumbres Etapa 1",
        "Cemento gris Cumbres Etapa 3",
        "Cemento a granel Cumbres Etapa 5",
    ]


# ───── La obra que ya estaba ─────


def test_la_version_nueva_de_la_que_ya_estaba_choca_con_la_otra(abre, sube, etapa_1, etapa_2):
    publicar(*_con_quien(sube(etapa_2, cemento={"CostoUnitario": D("215.50")})))
    otro = {**EN_SACO, "CostoUnitario": D("230.00"), "Descripcion": "Cemento blanco"}
    archivo = sube(etapa_1, cemento=otro)

    pagina = abre(archivo)

    (fila,) = elementos(pagina, "[data-conflicto-con-el-almacen]")
    assert [texto(e) for e in elementos(fila, "[data-en-la-obra]")] == [
        "Cemento gris (bulto) $215.50 / bulto Cumbres Etapa 2",
        "Cemento gris (bulto) $200.00 / bulto Cumbres Etapa 1",
    ]
    assert "$230.00 / saco" in elemento(fila, "[data-costo-del-archivo]")
    with pytest.raises(PublicacionRechazada, match="MAT-CEM"):
        publicar(archivo.subido_por, archivo)
    publicar(archivo.subido_por, archivo, resoluciones={"MAT-CEM": CONSERVAR_EL_BULTO})
    cemento = _insumo(etapa_1)
    assert (cemento.unidad, cemento.descripcion, cemento.costo) == (
        "bulto",
        "Cemento gris",
        D("230.00"),
    )


def test_conservar_la_del_almacen_no_cambia_como_la_escribe_la_obra(sube, etapa_1, etapa_2):
    """Etapa 2 escribe «Ton.» y Etapa 1 «TON»: son la misma, y conservar deja la de Etapa 2."""
    publicar(*_con_quien(sube(etapa_2, varilla={**EN_TON, "UnidadMedida": "Ton."})))
    archivo = sube(etapa_2, varilla=EN_KG)

    [conflicto] = revisar(archivo).conflictos

    assert conflicto.opciones == {"almacen:Ton.": "Conservar la del almacén (Ton.)"}
    publicar(archivo.subido_por, archivo, resoluciones={"MAT-VAR": "almacen:Ton."})
    assert _insumo(etapa_2, "MAT-VAR").unidad == "Ton."
    assert _insumo(etapa_1, "MAT-VAR").unidad == "TON"


# ───── Si además choca dentro de la obra ─────


def _en_otro_presupuesto_en_saco() -> bytes:
    return de_otro_archivo(**recursos(varilla=EN_TON, cemento=EN_SACO))


def test_si_choca_tambien_dentro_de_la_obra_manda_el_almacen(abre, sube, etapa_2):
    publicar(*_con_quien(sube(etapa_2)))
    archivo = sube(etapa_2, _en_otro_presupuesto_en_saco())

    pagina = abre(archivo)

    assert elementos(pagina, "[data-conflictos]") == []
    (fila,) = elementos(pagina, "[data-conflicto-con-el-almacen]")
    assert "Arboleda sintético" in fila  # el otro presupuesto de la obra
    formulario = elemento(pagina, "[data-publicar]")
    assert formulario.count('name="resolucion-MAT-CEM"') == 1
    assert "Conservar la del almacén (bulto)" in formulario
    with pytest.raises(PublicacionRechazada, match="MAT-CEM"):
        publicar(archivo.subido_por, archivo, resoluciones={"MAT-CEM": "archivo"})
    publicar(archivo.subido_por, archivo, resoluciones={"MAT-CEM": CONSERVAR_EL_BULTO})
    assert _insumo(etapa_2).unidad == "bulto"


def test_el_rechazo_dice_de_cada_clave_lo_que_falta_decidir(abre, sube, etapa_2):
    """Del cemento, en otra unidad que en el almacén, solo la unidad; de la varilla, con otra
    descripción que en otro presupuesto de la obra, también la descripción."""
    publicar(*_con_quien(sube(etapa_2)))
    corrugada = {**EN_TON, "Descripcion": "Varilla corrugada"}
    archivo = sube(etapa_2, de_otro_archivo(**recursos(cemento=EN_SACO, varilla=corrugada)))

    formulario = elemento(abre(archivo), "[data-publicar]")
    assert "MAT-CEM: unidad:<" in formulario
    assert "MAT-VAR: unidad y descripción:<" in formulario
    with pytest.raises(PublicacionRechazada) as rechazo:
        publicar(*_con_quien(archivo))
    assert str(rechazo.value) == (
        "Falta decidir la unidad de: MAT-CEM. Falta decidir la unidad y descripción de: MAT-VAR."
    )


@pytest.mark.parametrize(("resolucion", "queda"), [("obra", "bulto"), ("archivo", "saco")])
def test_en_una_obra_que_no_comparte_el_mismo_choque_ofrece_las_dos(
    abre, sube, cumbres, resolucion, queda
):
    fresnos = crear_obra("Los Fresnos")
    publicar(*_con_quien(sube(fresnos)))
    archivo = sube(fresnos, _en_otro_presupuesto_en_saco())

    pagina = abre(archivo)

    assert elementos(pagina, "[data-conflictos-con-el-almacen]") == []
    assert elementos(elemento(pagina, "[data-conflictos]"), "[data-conflicto=MAT-CEM]")
    formulario = elemento(pagina, "[data-publicar]")
    assert "Conservar la de la obra" in formulario and "Tomar la de este archivo" in formulario
    assert "almacén (" not in formulario
    publicar(archivo.subido_por, archivo, resoluciones={"MAT-CEM": resolucion})
    assert _insumo(fresnos).unidad == queda


def test_conservar_la_de_la_obra_tampoco_puede_chocar_con_el_almacen(sube, etapa_1, etapa_2):
    """En Etapa 2 la clave quedó de antes como mano de obra, en HR. El archivo la trae como
    material en bulto, que es la del almacén: conservar la HR metería otra unidad al almacén."""
    publicar(*_con_quien(sube(etapa_2)))
    Insumo.objects.filter(pk=_insumo(etapa_2).pk).update(tipo=TipoRecurso.MANO_DE_OBRA, unidad="HR")
    archivo = sube(etapa_2, de_otro_archivo(**recursos(varilla=EN_TON)))

    [conflicto] = revisar(archivo).conflictos

    assert list(conflicto.opciones) == [CONSERVAR_EL_BULTO]
    publicar(archivo.subido_por, archivo, resoluciones={"MAT-CEM": CONSERVAR_EL_BULTO})
    assert _insumo(etapa_2).unidad == _insumo(etapa_1).unidad == "bulto"


def test_otra_descripcion_dentro_de_la_obra_se_resuelve_como_siempre(abre, sube, etapa_2):
    """Con la unidad del almacén: el conflicto es de la obra, con sus dos opciones, y además se
    avisa de la otra obra."""
    publicar(*_con_quien(sube(etapa_2)))
    blanco = recursos(varilla=EN_TON, cemento={"Descripcion": "Cemento blanco"})
    archivo = sube(etapa_2, de_un_tercer_archivo("Banquetas", **blanco))

    pagina = abre(archivo)

    assert elementos(pagina, "[data-conflicto=MAT-CEM]")
    assert elementos(pagina, "[data-conflictos-con-el-almacen]") == []
    assert elementos(pagina, "[data-otra-descripcion=MAT-CEM]")
    publicar(archivo.subido_por, archivo, resoluciones={"MAT-CEM": "archivo"})
    assert _insumo(etapa_2).descripcion == "Cemento blanco"


# ───── Lo que cambió desde que se revisó ─────


def test_el_conflicto_que_aparece_al_publicar_se_rechaza_y_la_pagina_lo_ofrece(
    client, ines, abre, sube, monkeypatch
):
    """Entre la revisión del POST y la publicación, conectan la obra a un almacén que tiene el
    cemento en bulto. La revisión que mandó la vista no lo traía."""
    etapa_1, etapa_2 = crear_obra("Cumbres Etapa 1"), crear_obra("Cumbres Etapa 2")
    publicar_sintetico(etapa_1, archivo_sintetico(**recursos(varilla=EN_TON)))
    archivo = sube(etapa_2, cemento=EN_SACO)
    _sin_nada_que_decir(abre(archivo))
    de_verdad = publicacion.publicar

    def publicar_tras_conectarla(*args, **opciones):
        monkeypatch.setattr(publicacion, "publicar", de_verdad)
        almacenes.conectar(ines, etapa_2, almacenes.de(etapa_1))
        return de_verdad(*args, **opciones)

    monkeypatch.setattr(publicacion, "publicar", publicar_tras_conectarla)
    url = reverse("presupuesto:revisar", args=[archivo.pk])

    rechazada = client.post(url, {"tipo": "urbanizacion", "nombre": "Prototipo A"})

    assert rechazada.status_code == 200
    assert elementos(rechazada.text, "[data-conflicto-con-el-almacen=MAT-CEM]")
    formulario = elemento(rechazada.text, "[data-publicar]")
    assert "Falta decidir la unidad de: MAT-CEM." in formulario
    assert "Conservar la del almacén (bulto)" in formulario
    assert 'value="Prototipo A"' in formulario  # lo que ya había escrito sigue
    assert not Presupuesto.objects.filter(obra=etapa_2).exists()

    elegida = {"tipo": "urbanizacion", "resolucion-MAT-CEM": CONSERVAR_EL_BULTO}
    assert client.post(url, elegida).status_code == 302
    assert _insumo(etapa_2).unidad == "bulto"


@pytest.mark.parametrize("con_el_almacen", [True, False])
@pytest.mark.parametrize("mientras", ["saco", "costal"])
def test_conservar_en_una_obra_sola_no_deshace_lo_que_se_decidio_despues_de_revisar(
    sube, monkeypatch, con_el_almacen, mientras
):
    """Se revisó con el cemento de la obra en bulto; antes de publicar, otro presupuesto tomó
    `mientras`. Conservar deja la que tiene la obra, no la que tenía al revisar."""
    if not con_el_almacen:  # sin quien compare entre obras, la revisión no se rehace
        monkeypatch.setattr(publicacion, "_entre_obras", None)
    fresnos = crear_obra("Los Fresnos")
    publicar(*_con_quien(sube(fresnos)))
    archivo = sube(fresnos, _en_otro_presupuesto_en_saco())
    revision = revisar(archivo)
    assert [c.clave for c in revision.conflictos] == ["MAT-CEM"]
    tercero = recursos(varilla=EN_TON, cemento={"UnidadMedida": mientras})
    otro = sube(fresnos, de_un_tercer_archivo("Banquetas", **tercero))
    publicar(otro.subido_por, otro, resoluciones={"MAT-CEM": "archivo"})

    publicar(archivo.subido_por, archivo, resoluciones={"MAT-CEM": "obra"}, revision=revision)

    assert _insumo(fresnos).unidad == mientras


def test_si_el_almacen_paso_a_otra_unidad_lo_elegido_ya_no_vale(sube, etapa_1, etapa_2):
    """Se eligió conservar el bulto; mientras tanto Etapa 1, sola con la clave, la pasó a TON."""
    archivo = sube(etapa_2, cemento=EN_SACO)
    revision = revisar(archivo)
    en_ton = {**EN_BULTO, "UnidadMedida": "TON"}
    publicar(*_con_quien(sube(etapa_1, cemento=en_ton)))

    with pytest.raises(PublicacionRechazada, match="MAT-CEM"):
        publicar(
            archivo.subido_por,
            archivo,
            resoluciones={"MAT-CEM": CONSERVAR_EL_BULTO},
            revision=revision,
        )
    assert [c.unidad_del_almacen for c in revision.conflictos] == ["bulto"]  # no se modifica


def test_si_ya_no_comparte_el_conflicto_con_el_almacen_desaparece(ines, sube, etapa_1, etapa_2):
    archivo = sube(etapa_2, cemento=EN_SACO)
    revision = revisar(archivo)
    assert len(revision.conflictos) == 1
    almacenes.separar(ines, etapa_2, almacenes.de(etapa_1))

    publicar(archivo.subido_por, archivo, revision=revision)

    assert _insumo(etapa_2).unidad == "saco"


# ───── Las dos preguntas, conectar y publicar, dicen lo mismo ─────


@pytest.mark.parametrize(
    "claves",
    [
        {},
        {"cemento": EN_SACO},
        {"varilla": EN_KG},
        {"cemento": SIN_UNIDAD},
        {"cemento": DE_MANO_DE_OBRA},
        {"herramienta": {"UnidadMedida": "pza"}},
    ],
)
def test_conectar_y_publicar_impiden_las_mismas_claves(sube, etapa_1, etapa_2, claves):
    suelta = crear_obra("Suelta")
    publicar(*_con_quien(sube(suelta, **claves)))
    impiden = next(
        m.impedimentos for m in almacenes.por_conectar(almacenes.de(etapa_1)) if m.obra == suelta
    )

    conflictos = revisar(sube(etapa_2, **claves)).conflictos

    assert [m.split()[0] for m in impiden] == [c.clave for c in conflictos]
    assert len(conflictos) == len(claves)
