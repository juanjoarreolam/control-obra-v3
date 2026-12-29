"""Conectar y separar una obra a la vez que otros mueven su material, abren un conteo o conectan
otras, con el arnés de hilos: o entra uno primero y el otro ya lo ve, o al revés. Nunca queda
material en un almacén sin obras ni una obra sin almacén.

Conectar se detiene al dejar su renglón en el historial: ya cambió la liga y tiene sus candados,
sin confirmar. Quien mueve material, al entrar a la unidad de trabajo."""

import contextlib
from decimal import Decimal as D

import pytest
from django.db import transaction

from almacen import almacenes, conteos, libro, traspasos
from almacen.models import Almacen, Conteo, Movimiento
from almacen.tests.almacen_comun import compartir
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from cuentas import historial
from obras import parametros
from obras.models import Obra
from obras.tests.utiles import crear_administrador, crear_obra, crear_usuario
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

YA_TIENE = "Cumbres Etapa 2 ya tiene movimientos de almacén: no puede cambiar de almacén."


@pytest.fixture
def ines():
    return crear_administrador("ines")


@pytest.fixture
def tomas():
    return crear_usuario("tomas")


@pytest.fixture
def etapa_1(tomas):
    """Con 100 bultos de cemento en su almacén."""
    obra = crear_obra("Cumbres Etapa 1")
    _entra(_insumo(obra, unidad="bulto"), "100", tomas)
    return obra


@pytest.fixture
def etapa_2():
    return crear_obra("Cumbres Etapa 2")


@pytest.fixture
def al_conectar(monkeypatch):
    return hilos.detener(monkeypatch, historial, "registrar")


@pytest.fixture
def al_mover(monkeypatch):
    return hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")


def _entra(insumo, cantidad, quien):
    libro.registrar_entrada(
        insumo, Cantidad(D(cantidad)), costo_unitario=D("200"), origen=insumo.obra, quien=quien
    )


def _conecta(quien, obra, al_de):
    destino = almacenes.de(al_de)
    return lambda: almacenes.conectar(quien, obra, destino)


def _todo_en_su_lugar():
    """Cada obra con su almacén, ninguno sin obras y ningún movimiento en uno que no surte a su
    obra."""
    obras = set(Obra.objects.values_list("pk", flat=True))
    suyos = almacenes.ligas(obras)
    assert suyos.keys() == obras
    assert set(suyos.values()) == set(Almacen.objects.values_list("pk", flat=True))
    for obra, almacen in Movimiento.objects.values_list("insumo__obra", "existencia__almacen"):
        assert suyos[obra] == almacen


# ───── Contra mover material ─────


@pytest.mark.parametrize(
    ("clave", "queda"),
    [
        ("MAT-CEM", D("120")),  # la existencia ya está en el almacén nuevo
        ("MAT-ARE", D("20")),  # es la primera entrada de la clave: nace en el nuevo
    ],
)
def test_la_entrada_que_espera_a_conectar_queda_en_el_almacen_nuevo(
    etapa_1, etapa_2, ines, tomas, al_conectar, clave, queda
):
    insumo = _insumo(etapa_2, clave=clave, unidad="bulto")

    conecta, entra = hilos.la_segunda_espera(
        al_conectar, _conecta(ines, etapa_2, etapa_1), lambda: _entra(insumo, "20", tomas)
    )

    assert conecta.resultado() is True
    entra.resultado()
    assert libro.existencia(insumo) == queda
    assert almacenes.de(etapa_2) == almacenes.de(etapa_1)
    _todo_en_su_lugar()


def test_la_salida_que_espera_a_conectar_saca_de_lo_comun(
    etapa_1, etapa_2, ines, tomas, al_conectar
):
    """Antes de conectarse no tenía ni un bulto: con el almacén viejo se habría rechazado."""
    cemento = _insumo(etapa_2, unidad="bulto")

    conecta, sale = hilos.la_segunda_espera(
        al_conectar,
        _conecta(ines, etapa_2, etapa_1),
        lambda: libro.registrar_salida(cemento, Cantidad(D("1")), origen=etapa_2, quien=tomas),
    )

    conecta.resultado()
    sale.resultado()
    assert libro.existencia(cemento) == D("99")


@pytest.mark.parametrize("ya_tiene_su_existencia", [False, True])
def test_la_primera_entrada_de_una_clave_que_entra_antes_impide_conectar(
    etapa_1, etapa_2, ines, tomas, al_mover, ya_tiene_su_existencia
):
    """Con la existencia ya creada, sin mover (la deja capturar un conteo), la unidad la toma a la
    primera: la liga la comparte en esa misma consulta."""
    arena = _insumo(etapa_2, clave="MAT-ARE")
    if ya_tiene_su_existencia:
        libro.preparar_existencias([arena])

    entra, conecta = hilos.la_segunda_espera(
        al_mover, lambda: _entra(arena, "20", tomas), _conecta(ines, etapa_2, etapa_1)
    )

    entra.resultado()
    with pytest.raises(almacenes.AlmacenRechazado) as rechazo:
        conecta.resultado()
    assert str(rechazo.value) == YA_TIENE
    assert libro.existencia(arena) == D("20")
    assert almacenes.de(etapa_2) != almacenes.de(etapa_1)
    _todo_en_su_lugar()


def test_la_entrada_que_espera_a_separar_queda_en_el_almacen_nuevo(
    etapa_1, etapa_2, ines, tomas, al_conectar
):
    comun = almacenes.de(etapa_1)
    compartir(etapa_1, etapa_2)
    Almacen.objects.filter(ligas=None).delete()  # el que `compartir` dejó sin obras
    cemento = _insumo(etapa_2, unidad="bulto")

    separa, entra = hilos.la_segunda_espera(
        al_conectar,
        lambda: almacenes.separar(ines, etapa_2, comun),
        lambda: _entra(cemento, "20", tomas),
    )

    assert separa.resultado() == almacenes.de(etapa_2) != comun
    entra.resultado()
    assert libro.existencia(cemento) == D("20")
    _todo_en_su_lugar()


def test_conectar_espera_a_quien_da_de_alta_un_insumo_en_el_almacen(
    etapa_1, etapa_2, ines, al_mover
):
    """Quien abrió la unidad con `altas_en` compara la unidad de la clave nueva con la de todas las
    obras del almacén: ninguna entra hasta que termine."""
    _insumo(etapa_2, clave="MAT-VAR", unidad="KG")
    varilla = _insumo(crear_obra("Los Fresnos"), clave="MAT-VAR", unidad="TON")

    def da_de_alta():
        with libro.unidad_de_trabajo([varilla], altas_en=[etapa_1]):
            _insumo(etapa_1, clave="MAT-VAR", unidad="TON")

    alta, conecta = hilos.la_segunda_espera(al_mover, da_de_alta, _conecta(ines, etapa_2, etapa_1))

    alta.resultado()
    with pytest.raises(almacenes.AlmacenRechazado, match="MAT-VAR está en TON"):
        conecta.resultado()


def test_conectar_espera_al_traspaso_que_da_de_alta_la_clave_en_el_almacen(
    etapa_1, etapa_2, ines, tomas, al_mover
):
    """El envío da de alta MAT-VAR en Etapa 1 al final: si Etapa 2 entrara mientras tanto, la
    varilla quedaría en KG y en TON en el mismo almacén."""
    varilla = _insumo(crear_obra("Los Fresnos"), clave="MAT-VAR", unidad="KG")
    _entra(varilla, "100", tomas)
    _insumo(etapa_2, clave="MAT-VAR", unidad="TON")

    envia, conecta = hilos.la_segunda_espera(
        al_mover,
        lambda: traspasos.enviar(
            tomas, varilla.obra, etapa_1, [traspasos.PorEnviar(varilla, D("100"))]
        ),
        _conecta(ines, etapa_2, etapa_1),
    )

    envia.resultado()
    with pytest.raises(almacenes.AlmacenRechazado) as rechazo:
        conecta.resultado()
    assert str(rechazo.value) == (
        "MAT-VAR está en KG en Cumbres Etapa 1 y en TON en Cumbres Etapa 2."
    )
    assert almacenes.de(etapa_2) != almacenes.de(etapa_1)


# ───── Contra abrir un conteo ─────


@pytest.mark.parametrize("de_la_que_se_mueve", [True, False])
def test_abrir_un_conteo_espera_a_conectar_y_lo_abre_en_el_almacen_comun(
    etapa_1, etapa_2, ines, tomas, al_conectar, de_la_que_se_mueve
):
    obra = etapa_2 if de_la_que_se_mueve else etapa_1

    conecta, abre = hilos.la_segunda_espera(
        al_conectar, _conecta(ines, etapa_2, etapa_1), lambda: conteos.crear(tomas, obra)
    )

    assert conecta.resultado() is True
    assert abre.resultado().obra == obra
    assert abre.resultado().almacen == almacenes.de(etapa_2) == almacenes.de(etapa_1)


@pytest.mark.parametrize(
    ("de_la_que_se_mueve", "motivo"),
    [(True, YA_TIENE), (False, "«Cumbres Etapa 1» tiene un conteo físico en captura")],
)
def test_conectar_espera_a_quien_abre_un_conteo_y_se_rechaza(
    etapa_1, etapa_2, ines, tomas, monkeypatch, de_la_que_se_mueve, motivo
):
    obra = etapa_2 if de_la_que_se_mueve else etapa_1
    al_abrir = hilos.detener(monkeypatch, almacenes, "fijar")  # tomado y sin crearlo todavía

    abre, conecta = hilos.la_segunda_espera(
        al_abrir, lambda: conteos.crear(tomas, obra), _conecta(ines, etapa_2, etapa_1)
    )

    abre.resultado()
    with pytest.raises(almacenes.AlmacenRechazado) as rechazo:
        conecta.resultado()
    assert str(rechazo.value).startswith(motivo)
    assert Conteo.objects.count() == 1
    assert almacenes.de(etapa_2) != almacenes.de(etapa_1)


def test_capturar_un_conteo_que_se_descarta_mientras_se_conecta_la_obra_lo_dice(
    etapa_1, etapa_2, ines, tomas, monkeypatch
):
    """La captura ya leyó el almacén de la obra y va a crear ahí la existencia: conectar espera, en
    vez de borrarle ese almacén."""
    conteo = conteos.crear(tomas, etapa_2)
    renglon = conteos.agregar(tomas, conteo, _insumo(etapa_2, clave="MAT-ARE"))
    al_leer_el_almacen = hilos.detener(monkeypatch, almacenes, "asegurar")

    def descarta_y_conecta():
        conteos.descartar(Conteo.objects.get(pk=conteo.pk))
        return _conecta(ines, etapa_2, etapa_1)()

    captura, conecta = hilos.la_segunda_espera(
        al_leer_el_almacen,
        lambda: conteos.capturar(tomas, conteo, {renglon: (D("5"), None)}),
        descarta_y_conecta,
    )

    (error,) = captura.resultado().errores
    assert error.endswith("El conteo ya se descartó.")
    assert conecta.resultado() is True
    _todo_en_su_lugar()


# ───── Contra otra conexión ─────


def test_conectar_a_b_y_b_a_a_a_la_vez_deja_una_sola_de_las_dos(etapa_2, ines, al_conectar):
    fresnos = crear_obra("Los Fresnos")
    suyo = almacenes.de(fresnos)

    una, otra = hilos.la_segunda_espera(
        al_conectar, _conecta(ines, etapa_2, fresnos), _conecta(ines, fresnos, etapa_2)
    )

    assert una.resultado() is True
    with pytest.raises(almacenes.AlmacenRechazado, match="«Cumbres Etapa 2» ya no existe"):
        otra.resultado()
    assert almacenes.de(etapa_2) == almacenes.de(fresnos) == suyo
    _todo_en_su_lugar()


@pytest.mark.parametrize("deja_el_de_menor_pk", [False, True])
def test_conectar_toma_los_dos_almacenes_por_pk_sea_cual_sea_el_que_deja(
    etapa_2, ines, deja_el_de_menor_pk
):
    """Por eso A→B y B→A a la vez no se traban: los dos esperan en el de menor pk, sin tener el que
    el otro necesita."""
    fresnos = crear_obra("Los Fresnos")
    menor, mayor = almacenes.de(etapa_2), almacenes.de(fresnos)
    assert menor.pk < mayor.pk
    obra, al_de = (etapa_2, fresnos) if deja_el_de_menor_pk else (fresnos, etapa_2)

    with transaction.atomic():
        Almacen.objects.select_for_update().get(pk=menor.pk)
        conecta = hilos.en_otro_hilo(_conecta(ines, obra, al_de))
        hilos.esperan_un_candado(1)
        # Mientras espera, el otro está libre: si ya lo tuviera, esto fallaría sin esperar.
        Almacen.objects.select_for_update(nowait=True).get(pk=mayor.pk)

    assert conecta.resultado() is True
    _todo_en_su_lugar()


def test_conectar_a_un_almacen_que_se_esta_quedando_sin_obras_se_rechaza(
    etapa_1, etapa_2, ines, al_conectar
):
    fresnos = crear_obra("Los Fresnos")

    una, otra = hilos.la_segunda_espera(
        al_conectar, _conecta(ines, etapa_2, etapa_1), _conecta(ines, fresnos, etapa_2)
    )

    una.resultado()
    with pytest.raises(almacenes.AlmacenRechazado, match="ya no existe"):
        otra.resultado()
    assert almacenes.de(fresnos).nombre == "Los Fresnos"
    _todo_en_su_lugar()


def test_conectar_dos_obras_a_un_almacen_que_otro_esta_separando(
    etapa_1, etapa_2, ines, al_conectar
):
    fresnos, alameda = crear_obra("Los Fresnos"), crear_obra("Alameda")
    comun = compartir(etapa_1, alameda)
    Almacen.objects.filter(ligas=None).delete()  # el que `compartir` dejó sin obras

    separa = hilos.en_otro_hilo(lambda: almacenes.separar(ines, alameda, comun))
    al_conectar.esperar()
    try:
        entran = [
            hilos.en_otro_hilo(_conecta(ines, etapa_2, etapa_1)),
            hilos.en_otro_hilo(_conecta(ines, fresnos, etapa_1)),
        ]
        hilos.esperan_un_candado(2)
    finally:
        al_conectar.soltar()

    assert separa.resultado().nombre == "Alameda"
    assert [hilo.resultado() for hilo in entran] == [True, True]
    assert almacenes.obras(comun) == [etapa_1, etapa_2, fresnos]
    _todo_en_su_lugar()


def test_todas_a_la_vez_y_sin_detener_a_nadie_terminan_o_se_rechazan(ines, tomas):
    """Cuatro obras en círculo, cada una al almacén de la siguiente, mientras a dos les entra
    material: el orden que toque, sin trabarse."""
    obras = [crear_obra(f"Privada {n}") for n in range(4)]
    cementos = [_insumo(obra, unidad="bulto") for obra in obras]

    corridas = hilos.a_la_vez(
        *(_conecta(ines, obra, obras[(n + 1) % 4]) for n, obra in enumerate(obras)),
        lambda: _entra(cementos[0], "20", tomas),
        lambda: _entra(cementos[2], "7", tomas),
    )

    for hilo in corridas[:4]:
        with contextlib.suppress(almacenes.AlmacenRechazado):
            hilo.resultado()
    for hilo in corridas[4:]:
        hilo.resultado()
    _todo_en_su_lugar()
    hay = {almacenes.de(o).pk: libro.existencia(c) for o, c in zip(obras, cementos, strict=True)}
    assert sum(hay.values()) == D("27")


# ───── Contra el nombre de la obra ─────


def test_renombrar_la_obra_mientras_se_separa_renombra_el_almacen_que_estrena(
    etapa_1, etapa_2, ines, al_conectar
):
    """El común se llama como Etapa 2: ese, que se queda con la otra obra, no cambia de nombre."""
    comun = compartir(etapa_2, crear_obra("Alameda"))
    antes = etapa_2.nombre

    def renombra():
        parametros.cambiar(
            ines,
            Obra.objects.get(pk=etapa_2.pk),
            nombre="Torre Norte",
            fecha_de_corte=etapa_2.fecha_de_corte,
            umbral_de_autorizacion=etapa_2.umbral_de_autorizacion,
        )

    separa, cambia = hilos.la_segunda_espera(
        al_conectar, lambda: almacenes.separar(ines, etapa_2, comun), renombra
    )

    separa.resultado()
    cambia.resultado()
    comun.refresh_from_db()
    assert comun.nombre == antes
    assert almacenes.de(etapa_2).nombre == "Torre Norte"
