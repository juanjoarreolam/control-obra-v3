"""Publicar en una obra a la vez que otros cambian qué claves hay en su almacén (ADR 0010, enmienda
del ticket #218), con el arnés de hilos: conectar una obra, publicar en otra del mismo almacén o dar
de alta la clave. El segundo espera y ya ve lo que dejó el primero: nunca queda la misma clave en
dos unidades en un almacén.

Publicar se detiene ya con los insumos escritos y sin confirmar; conectar, al dejar su renglón en el
historial; quien da de alta una clave o mueve material, al entrar a la unidad de trabajo."""

import contextlib
from decimal import Decimal as D

import pytest

from almacen import almacenes, libro, traspasos
from almacen.tests.almacen_comun import compartir
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from cuentas import historial
from obras.models import Obra
from obras.tests.utiles import crear_administrador, crear_obra, crear_usuario
from presupuesto import lotificacion
from presupuesto.models import Insumo, Version
from presupuesto.publicacion import PublicacionRechazada, publicar, revisar, subir
from presupuesto.tests.utiles import (
    archivo_sintetico,
    con_unidades_de_opus,
    de_otro_archivo,
    publicar_sintetico,
    recursos_con,
)
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def ines():
    return crear_administrador("ines")


@pytest.fixture
def tomas():
    return crear_usuario("tomas")


@pytest.fixture
def etapa_1():
    return crear_obra("Cumbres Etapa 1")


@pytest.fixture
def etapa_2():
    return crear_obra("Cumbres Etapa 2")


@pytest.fixture
def comparten(etapa_1, etapa_2):
    return compartir(etapa_1, etapa_2)


@pytest.fixture
def al_publicar(monkeypatch):
    return hilos.detener(monkeypatch, lotificacion, "que_vuelven")


@pytest.fixture
def al_conectar(monkeypatch):
    return hilos.detener(monkeypatch, historial, "registrar")


@pytest.fixture
def al_mover(monkeypatch):
    return hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")


def _publica(quien, obra, unidad, contenido=None, **opciones):
    """Publicar el sintético (o `contenido`) con el cemento en `unidad`, como la vista: con la
    revisión hecha antes, que no traía ningún conflicto."""
    contenido = contenido or con_unidades_de_opus({"MAT-CEM": unidad})
    archivo = subir(quien, obra, "a.json.gz", contenido)
    revision = revisar(archivo, con_avisos=False)
    assert revision.conflictos == []
    return lambda: publicar(quien, archivo, revision=revision, **opciones)


def _publicado(obra, unidad="bulto"):
    publicar_sintetico(obra, con_unidades_de_opus({"MAT-CEM": unidad}))


def _unidades_del_cemento() -> dict[str, str]:
    return dict(Insumo.objects.filter(clave="MAT-CEM").values_list("obra__nombre", "unidad"))


# ───── Contra conectar ─────


@pytest.mark.parametrize("ya_tenia_presupuesto", [False, True])
def test_publicar_espera_a_conectar_y_ve_el_choque(
    etapa_1, etapa_2, ines, al_conectar, ya_tenia_presupuesto
):
    _publicado(etapa_1)
    if ya_tenia_presupuesto:
        _publicado(etapa_2)
    publica = _publica(ines, etapa_2, "saco")
    destino = almacenes.de(etapa_1)

    conecta, publicacion = hilos.la_segunda_espera(
        al_conectar, lambda: almacenes.conectar(ines, etapa_2, destino), publica
    )

    assert conecta.resultado() is True
    with pytest.raises(PublicacionRechazada, match="MAT-CEM"):
        publicacion.resultado()
    assert set(_unidades_del_cemento().values()) == {"bulto"}
    # Control: otra versión, en bulto, sí se publica.
    _publica(ines, etapa_2, "bulto")()
    assert _unidades_del_cemento() == {"Cumbres Etapa 1": "bulto", "Cumbres Etapa 2": "bulto"}


@pytest.mark.parametrize("ya_tenia_presupuesto", [False, True])
@pytest.mark.parametrize("en_la_que_se_mueve", [False, True])
def test_conectar_espera_a_publicar_y_ve_el_choque(
    etapa_1, etapa_2, ines, al_publicar, ya_tenia_presupuesto, en_la_que_se_mueve
):
    publica_en, la_otra = (etapa_2, etapa_1) if en_la_que_se_mueve else (etapa_1, etapa_2)
    _publicado(la_otra)
    if ya_tenia_presupuesto:
        _publicado(publica_en)
    destino = almacenes.de(etapa_1)

    publicacion, conecta = hilos.la_segunda_espera(
        al_publicar,
        _publica(ines, publica_en, "saco"),
        lambda: almacenes.conectar(ines, etapa_2, destino),
    )

    publicacion.resultado()
    with pytest.raises(almacenes.AlmacenRechazado, match="MAT-CEM está en"):
        conecta.resultado()
    assert almacenes.de(etapa_2) != almacenes.de(etapa_1)
    assert _unidades_del_cemento() == {publica_en.nombre: "saco", la_otra.nombre: "bulto"}


# ───── Contra publicar en otra obra del almacén ─────


@pytest.mark.parametrize("ya_tenian_presupuesto", [False, True])
@pytest.mark.parametrize("primero_la_1", [True, False])
def test_dos_obras_del_almacen_que_publican_a_la_vez(
    etapa_1, etapa_2, comparten, ines, al_publicar, ya_tenian_presupuesto, primero_la_1
):
    """Ninguna de las dos revisiones traía el choque: en ese momento la clave no estaba en la
    otra."""
    una, otra = (etapa_1, etapa_2) if primero_la_1 else (etapa_2, etapa_1)
    if ya_tenian_presupuesto:
        con_otra_clave = archivo_sintetico(recursos=recursos_con("MAT-CEM", Clave="MAT-CAL"))
        publicar_sintetico(una, con_otra_clave)
        publicar_sintetico(otra, con_otra_clave)
    gana, pierde = _publica(ines, una, "bulto"), _publica(ines, otra, "saco")

    primera, segunda = hilos.la_segunda_espera(al_publicar, gana, pierde)

    primera.resultado()
    with pytest.raises(PublicacionRechazada, match="MAT-CEM"):
        segunda.resultado()
    assert Insumo.objects.get(obra=una, clave="MAT-CEM").unidad == "bulto"
    assert Version.objects.filter(presupuesto__obra=otra).count() == int(ya_tenian_presupuesto)


def test_dos_obras_del_almacen_con_la_misma_unidad_publican_las_dos(
    etapa_1, etapa_2, comparten, ines, al_publicar
):
    primera, segunda = hilos.la_segunda_espera(
        al_publicar, _publica(ines, etapa_1, "bulto"), _publica(ines, etapa_2, "Bulto.")
    )

    primera.resultado()
    segunda.resultado()
    assert _unidades_del_cemento() == {"Cumbres Etapa 1": "bulto", "Cumbres Etapa 2": "Bulto."}


# ───── En la misma obra, que no comparte ─────


def test_dos_presupuestos_nuevos_de_una_obra_sola_no_se_cambian_la_unidad(
    etapa_1, ines, al_publicar
):
    """Ninguna de las dos revisiones traía el choque: la obra todavía no tenía la clave."""
    en_saco = de_otro_archivo(recursos=recursos_con("MAT-CEM", UnidadMedida="saco"))

    primera, segunda = hilos.la_segunda_espera(
        al_publicar,
        _publica(ines, etapa_1, "bulto"),
        _publica(ines, etapa_1, "saco", en_saco),
    )

    primera.resultado()
    with pytest.raises(PublicacionRechazada, match="MAT-CEM"):
        segunda.resultado()
    assert _unidades_del_cemento() == {"Cumbres Etapa 1": "bulto"}
    # Control: en la misma unidad, el segundo presupuesto sí se publica.
    _publica(ines, etapa_1, "bulto", de_otro_archivo())()
    assert Version.objects.count() == 2


# ───── Contra el primer movimiento de la clave ─────


@pytest.mark.parametrize("comparte", [True, False])
def test_publicar_espera_a_la_primera_entrada_y_ve_que_ya_se_movio(
    etapa_1, etapa_2, ines, tomas, al_mover, comparte
):
    """Nadie más tiene la clave. Al revisar no se había movido y cambiarle la unidad era una
    modificación en Opus; la entrada sin confirmar la fija en bulto."""
    if comparte:
        compartir(etapa_1, etapa_2)
    _publicado(etapa_1)
    cemento = Insumo.objects.get(clave="MAT-CEM")

    entrada, publicacion = hilos.la_segunda_espera(
        al_mover,
        lambda: libro.registrar_entrada(
            cemento, Cantidad(D("5")), costo_unitario=D("200"), origen=etapa_1, quien=tomas
        ),
        _publica(ines, etapa_1, "saco"),
    )

    entrada.resultado()
    with pytest.raises(PublicacionRechazada, match="MAT-CEM"):
        publicacion.resultado()
    assert _unidades_del_cemento() == {"Cumbres Etapa 1": "bulto"}
    assert libro.existencia(cemento) == D("5")


@pytest.mark.parametrize("da_de_alta", [False, True])
def test_quien_estrena_una_existencia_pide_el_almacen_antes_que_los_insumos(
    etapa_1, etapa_2, ines, tomas, al_conectar, da_de_alta
):
    """La existencia que crea apunta al almacén. Si lo pidiera al confirmar, ya con el insumo
    compartido, se cruzaría con quien publica, que tiene el almacén y pide el insumo."""
    _publicado(etapa_1)
    cemento = Insumo.objects.get(clave="MAT-CEM")

    def entra():
        with libro.unidad_de_trabajo([cemento], altas_en=[etapa_1] if da_de_alta else []) as unidad:
            unidad.entrada(
                cemento, Cantidad(D("5")), costo_unitario=D("200"), origen=etapa_1, quien=tomas
            )

    destino = almacenes.de(etapa_1)
    conecta = hilos.en_otro_hilo(lambda: almacenes.conectar(ines, etapa_2, destino))
    al_conectar.esperar()
    try:
        entrada = hilos.en_otro_hilo(entra)
        hilos.esperan_un_candado(1)
        # El insumo sigue libre: se le puede cambiar mientras la entrada espera.
        cambia = Insumo.objects.filter(pk=cemento.pk).update
        hilos.en_otro_hilo(lambda: cambia(costo=D("210"))).resultado(3)
    finally:
        al_conectar.soltar()

    assert conecta.resultado() is True
    entrada.resultado()
    assert libro.existencia(cemento) == D("5")


@pytest.mark.parametrize("da_de_alta", [True, False])
def test_quien_da_de_alta_comparte_de_una_vez_el_almacen_que_apenas_conoce(
    etapa_1, etapa_2, comparten, ines, tomas, al_conectar, monkeypatch, da_de_alta
):
    """Mientras esperaba, separaron la obra: el almacén nuevo lo pide hasta que le crea la
    existencia. Si para dar de alta una clave lo pidiera ahí con el candado menor, quien publica
    lo tomaría antes de que lo comparta. Sin dar de alta nada, publicar no espera."""
    _publicado(etapa_2)
    cemento = Insumo.objects.get(clave="MAT-CEM")
    al_pedirlo = hilos.detener(monkeypatch, almacenes, "pedir")

    def entra():
        with libro.unidad_de_trabajo([cemento], altas_en=[etapa_2] if da_de_alta else []) as unidad:
            unidad.entrada(
                cemento, Cantidad(D("5")), costo_unitario=D("200"), origen=etapa_2, quien=tomas
            )

    # Separar se detiene donde conectar: al dejar su renglón en el historial.
    separa, entrada = hilos.la_segunda_espera(
        al_conectar, lambda: almacenes.separar(ines, etapa_2, comparten), entra
    )
    al_pedirlo.esperar()
    try:
        publicacion = hilos.en_otro_hilo(_publica(ines, etapa_2, "bulto"))
        if da_de_alta:
            hilos.esperan_un_candado(1)
        else:
            publicacion.resultado(5)
    finally:
        al_pedirlo.soltar()

    assert separa.resultado() == almacenes.de(etapa_2)
    entrada.resultado()
    publicacion.resultado()
    assert libro.existencia(cemento) == D("5")


# ───── Contra quien da de alta la clave ─────


@pytest.fixture
def envia(tomas):
    """Los Fresnos, de otro almacén, envía cemento en bulto a la obra que se le diga."""
    cemento = _insumo(crear_obra("Los Fresnos"), unidad="bulto")
    libro.registrar_entrada(
        cemento, Cantidad(D("10")), costo_unitario=D("200"), origen=cemento.obra, quien=tomas
    )
    renglones = [traspasos.PorEnviar(cemento, D("4"))]
    return lambda a: lambda: traspasos.enviar(tomas, cemento.obra, a, renglones)


@pytest.mark.parametrize("publica_etapa_1", [True, False])
def test_publicar_espera_al_traspaso_que_da_de_alta_la_clave(
    etapa_1, etapa_2, comparten, ines, envia, al_mover, publica_etapa_1
):
    """La clave se da de alta en la primera del almacén, se nombre la que se nombre."""
    la_que_publica = etapa_1 if publica_etapa_1 else etapa_2

    envio, publicacion = hilos.la_segunda_espera(
        al_mover, envia(etapa_2), _publica(ines, la_que_publica, "saco")
    )

    envio.resultado()
    with pytest.raises(PublicacionRechazada, match="MAT-CEM"):
        publicacion.resultado()
    assert _unidades_del_cemento() == {"Los Fresnos": "bulto", "Cumbres Etapa 1": "bulto"}


def test_el_traspaso_que_da_de_alta_la_clave_espera_a_publicar(
    etapa_1, etapa_2, comparten, ines, envia, al_publicar
):
    publicacion, envio = hilos.la_segunda_espera(
        al_publicar, _publica(ines, etapa_2, "saco"), envia(etapa_2)
    )

    publicacion.resultado()
    with pytest.raises(traspasos.TraspasoRechazado, match="está en saco y aquí en bulto"):
        envio.resultado()
    assert _unidades_del_cemento() == {"Los Fresnos": "bulto", "Cumbres Etapa 2": "saco"}


def test_quien_da_de_alta_con_altas_en_espera_a_publicar_y_ve_la_clave(
    etapa_1, etapa_2, comparten, ines, al_publicar
):
    """Lo que hacen la salida y el traspaso de una clave que la obra no tiene: abren la unidad con
    `altas_en` y ya dentro comparan contra todas las obras del almacén."""

    varilla = _insumo(etapa_2, clave="MAT-VAR", unidad="TON")

    def da_de_alta():
        with libro.unidad_de_trabajo([varilla], altas_en=[etapa_1]):
            return _unidades_del_cemento()

    publicacion, alta = hilos.la_segunda_espera(
        al_publicar, _publica(ines, etapa_2, "saco"), da_de_alta
    )

    publicacion.resultado()
    assert alta.resultado() == {"Cumbres Etapa 2": "saco"}


# ───── A quien no estorba ─────


def test_publicar_no_detiene_a_quien_mueve_material_de_las_obras_del_almacen(
    etapa_1, etapa_2, comparten, ines, tomas, al_publicar
):
    varilla = _insumo(etapa_1, clave="MAT-VAR", unidad="TON")
    publicacion = hilos.en_otro_hilo(_publica(ines, etapa_2, "bulto"))
    al_publicar.esperar()
    try:
        hilos.en_otro_hilo(
            lambda: libro.registrar_entrada(
                varilla, Cantidad(D("3")), costo_unitario=D("9"), origen=etapa_1, quien=tomas
            )
        ).resultado(5)
    finally:
        al_publicar.soltar()

    publicacion.resultado()
    assert libro.existencia(varilla) == D("3")


def test_todos_a_la_vez_y_sin_detener_a_nadie_terminan_o_se_rechazan(
    etapa_1, etapa_2, comparten, ines, tomas
):
    """Publicar en tres obras, conectar la tercera y mover otra clave en dos: el orden que toque,
    sin trabarse y sin dos unidades en un almacén."""
    suelta = crear_obra("Suelta")
    varillas = [_insumo(obra, clave="MAT-VAR", unidad="TON") for obra in (etapa_1, suelta)]

    def entra(varilla):
        return lambda: libro.registrar_entrada(
            varilla, Cantidad(D("3")), costo_unitario=D("9"), origen=varilla.obra, quien=tomas
        )

    corridas = hilos.a_la_vez(
        _publica(ines, etapa_1, "bulto"),
        _publica(ines, etapa_2, "saco"),
        _publica(ines, suelta, "costal"),
        lambda: almacenes.conectar(ines, suelta, comparten),
        *(entra(varilla) for varilla in varillas),
    )

    for hilo in corridas:
        with contextlib.suppress(PublicacionRechazada, almacenes.AlmacenRechazado):
            hilo.resultado()
    suyos = almacenes.ligas(Obra.objects.values_list("pk", flat=True))
    en_cada_almacen: dict[int, set[str]] = {}
    for obra, unidad in Insumo.objects.filter(clave="MAT-CEM").values_list("obra", "unidad"):
        en_cada_almacen.setdefault(suyos[obra], set()).add(unidad)
    assert comparten.pk in en_cada_almacen  # alguna de las dos publicó
    assert [len(unidades) for unidades in en_cada_almacen.values()] == [1] * len(en_cada_almacen)
