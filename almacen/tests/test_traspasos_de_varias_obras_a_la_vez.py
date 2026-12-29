"""Traspasos entre almacenes que surten a varias obras, a la vez que otros envíos, que alguien
conecta o separa una obra del origen o del destino, y que se reciben dos veces, con el arnés de
hilos.

El envío se detiene al entrar a la unidad de trabajo: ya tomó las ligas, los dos almacenes y sus
existencias. Conectar y separar, al dejar su renglón en el historial: ya cambiaron la liga, sin
confirmar."""

from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from almacen import almacenes, claves, libro, traspasos
from almacen.models import Traspaso
from almacen.tests.almacen_comun import compartir
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from cuentas import historial
from obras.tests.utiles import crear_administrador, crear_obra, crear_usuario
from presupuesto.models import Insumo
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)


@pytest.fixture
def e():
    """«Cumbres» (dos etapas) y «Torres» (Norte y Sur), con 100 bulto y 50 m3 cada uno, que
    recibió su primera obra; las segundas tienen las claves y no han movido nada."""
    tomas = crear_usuario("tomas")
    obras = [
        crear_obra(n) for n in ("Cumbres Etapa 1", "Cumbres Etapa 2", "Torre Norte", "Torre Sur")
    ]
    for obra in obras:
        _insumo(obra, "MAT-CEM", "bulto")
        _insumo(obra, "MAT-ARE", "m3")
    for una, otra, nombre in ((*obras[:2], "Cumbres"), (*obras[2:], "Torres")):
        almacen = compartir(una, otra)
        almacen.nombre = nombre
        almacen.save()
        _entra(una, "MAT-CEM", "100", tomas)
        _entra(una, "MAT-ARE", "50", tomas)
    return SimpleNamespace(
        tomas=tomas,
        ines=crear_administrador("ines"),
        etapa_1=obras[0],
        etapa_2=obras[1],
        norte=obras[2],
        sur=obras[3],
    )


@pytest.fixture
def al_mover(monkeypatch):
    return hilos.detener_al_entrar(monkeypatch, libro, "unidad_de_trabajo")


@pytest.fixture
def al_cambiar_la_liga(monkeypatch):
    return hilos.detener(monkeypatch, historial, "registrar")


def _de(obra, clave) -> Insumo:
    return Insumo.objects.get(obra=obra, clave=clave)


def _entra(obra, clave, cantidad, quien):
    libro.registrar_entrada(
        _de(obra, clave), Cantidad(D(cantidad)), costo_unitario=D("10"), origen=obra, quien=quien
    )


def _envio(e, de, a, *renglones, insumos_de=None):
    """El envío de `de` a `a`, con las obras que hoy surte el destino, para correrlo en su hilo."""
    destino = almacenes.de(a)
    surtia = {obra.pk for obra in almacenes.obras(destino)}
    envia = [
        traspasos.PorEnviar(_de(insumos_de or de, clave), D(cantidad))
        for clave, cantidad in renglones
    ]
    return lambda: traspasos.enviar(e.tomas, de, destino, envia, surtia=surtia)


def _existencias(obra) -> tuple:
    return tuple(libro.existencia(_de(obra, clave)) for clave in ("MAT-CEM", "MAT-ARE"))


# ───── Dos envíos ─────


def test_dos_envios_cruzados_salen_los_dos(e, al_mover):
    """Cada uno desde una obra distinta y con las claves en otro orden: ninguno espera al otro con
    lo que el otro necesita."""
    ida = _envio(e, e.etapa_1, e.sur, ("MAT-CEM", "10"), ("MAT-ARE", "1"))
    vuelta = _envio(e, e.norte, e.etapa_2, ("MAT-ARE", "2"), ("MAT-CEM", "20"))

    uno, otro = hilos.la_segunda_espera(al_mover, ida, vuelta)

    uno.resultado()
    otro.resultado()
    assert _existencias(e.etapa_2) == (D("90"), D("49"))
    assert _existencias(e.sur) == (D("80"), D("48"))


def test_varios_envios_cruzados_al_mismo_tiempo_terminan(e):
    ida = _envio(e, e.etapa_2, e.norte, ("MAT-CEM", "10"), ("MAT-ARE", "1"))
    vuelta = _envio(e, e.sur, e.etapa_1, ("MAT-ARE", "2"), ("MAT-CEM", "20"))

    for hilo in hilos.a_la_vez(ida, vuelta, ida, vuelta):
        hilo.resultado()

    assert _existencias(e.etapa_1) == (D("80"), D("48"))
    assert _existencias(e.norte) == (D("60"), D("46"))


@pytest.fixture
def con_teja(e):
    """Los Fresnos y Alameda tienen teja, que ninguna de las dos etapas conoce, y las etapas no
    han movido nada: la primera alta va en Etapa 1."""
    e.arce_1, e.arce_2 = crear_obra("Arce Etapa 1"), crear_obra("Arce Etapa 2")
    compartir(e.arce_1, e.arce_2)
    _insumo(e.arce_2, "MAT-ARE", "m3")
    e.fresnos, e.alameda = crear_obra("Los Fresnos"), crear_obra("Alameda")
    return e


def _tejas(e, unidad_en_alameda="pza"):
    for obra, unidad in ((e.fresnos, "pza"), (e.alameda, unidad_en_alameda)):
        _insumo(obra, "MAT-TEJ", unidad)
        _entra(obra, "MAT-TEJ", "100", e.tomas)


def _dos_altas(e, monkeypatch):
    """Los Fresnos da de alta la teja en Etapa 1 y, antes de que confirme, Etapa 2 recibe arena:
    para el envío de Alameda, la obra con historia ya es la otra."""
    al_dar_de_alta = hilos.detener(monkeypatch, claves, "dar_de_alta")
    una = _envio(e, e.fresnos, e.arce_1, ("MAT-TEJ", "30"))
    otra = _envio(e, e.alameda, e.arce_1, ("MAT-TEJ", "5"))

    def recibe_etapa_2_y_envia_alameda():
        _entra(e.arce_2, "MAT-ARE", "1", e.tomas)
        assert almacenes.donde_dar_de_alta(almacenes.de(e.arce_1)) == e.arce_2
        return otra()

    return hilos.la_segunda_espera(al_dar_de_alta, una, recibe_etapa_2_y_envia_alameda)


def test_dos_envios_que_dan_de_alta_la_misma_clave_la_dan_de_alta_una_vez(con_teja, monkeypatch):
    e = con_teja
    _tejas(e)

    uno, otro = _dos_altas(e, monkeypatch)

    destinos = [h.resultado().renglones.get().insumo_destino for h in (uno, otro)]
    en_etapa_1 = _de(e.arce_1, "MAT-TEJ")
    assert destinos == [en_etapa_1, en_etapa_1]
    assert not Insumo.objects.filter(obra=e.arce_2, clave="MAT-TEJ").exists()


def test_el_segundo_que_da_de_alta_la_clave_en_otra_unidad_se_rechaza(con_teja, monkeypatch):
    e = con_teja
    _tejas(e, unidad_en_alameda="millar")

    uno, otro = _dos_altas(e, monkeypatch)

    uno.resultado()
    with pytest.raises(traspasos.TraspasoRechazado, match="en Arce Etapa 1 está en pza y aquí en"):
        otro.resultado()
    assert libro.existencia(_de(e.alameda, "MAT-TEJ")) == D("100")
    assert Traspaso.objects.count() == 1


def test_dos_envios_que_dan_de_alta_varias_claves_en_distinto_orden_no_se_traban(
    con_teja, monkeypatch
):
    """Las apartan por clave, las mande cada quien en el orden que las mande. La teja, la de en
    medio, ya la tiene apartada Torre Norte: si cada uno empezara por la suya, al soltarla se
    esperarían entre sí."""
    e, nuevas = con_teja, ("MAT-BLO", "MAT-TEJ", "MAT-VAR")
    for obra in (e.norte, e.fresnos, e.alameda):
        for clave in nuevas:
            _insumo(obra, clave, "pza")
            _entra(obra, clave, "100", e.tomas)
    al_dar_de_alta = hilos.detener(monkeypatch, claves, "dar_de_alta")

    de_en_medio = hilos.en_otro_hilo(_envio(e, e.norte, e.arce_1, ("MAT-TEJ", "1")))
    al_dar_de_alta.esperar()
    try:
        uno, otro = hilos.a_la_vez(
            _envio(e, e.fresnos, e.arce_1, *((clave, "2") for clave in nuevas)),
            _envio(e, e.alameda, e.arce_1, *((clave, "3") for clave in reversed(nuevas))),
        )
        hilos.esperan_un_candado(2)
    finally:
        al_dar_de_alta.soltar()

    for hilo in (de_en_medio, uno, otro):
        hilo.resultado()
    en_arce = Insumo.objects.filter(obra__in=[e.arce_1, e.arce_2], clave__in=nuevas)
    assert sorted(en_arce.values_list("clave", flat=True)) == [*nuevas]


# ───── Contra conectar y separar ─────


def test_el_envio_que_espera_a_conectar_una_obra_al_destino_se_rechaza(e, al_cambiar_la_liga):
    """No va a un almacén que ya no surte a las obras que se vieron."""
    nueva, destino = crear_obra("Cumbres Etapa 3"), almacenes.de(e.etapa_1)

    conecta, envia = hilos.la_segunda_espera(
        al_cambiar_la_liga,
        lambda: almacenes.conectar(e.ines, nueva, destino),
        _envio(e, e.norte, e.etapa_1, ("MAT-CEM", "10")),
    )

    assert conecta.resultado() is True
    with pytest.raises(traspasos.TraspasoRechazado, match="Etapa 2 y Cumbres Etapa 3"):
        envia.resultado()
    assert not Traspaso.objects.exists()
    assert _existencias(e.norte) == (D("100"), D("50"))


def test_conectar_una_obra_al_destino_espera_al_envio(e, al_mover):
    nueva, almacen = crear_obra("Cumbres Etapa 3"), almacenes.de(e.etapa_1)

    envia, conecta = hilos.la_segunda_espera(
        al_mover,
        _envio(e, e.norte, e.etapa_1, ("MAT-CEM", "10")),
        lambda: almacenes.conectar(e.ines, nueva, almacen),
    )

    assert envia.resultado().destino == almacen
    assert conecta.resultado() is True
    assert nueva in almacenes.obras(almacen)
    assert _existencias(e.norte) == (D("90"), D("50"))


def test_conectar_una_obra_al_origen_espera_al_envio(e, al_mover):
    nueva, almacen = crear_obra("Torre Este"), almacenes.de(e.norte)

    envia, conecta = hilos.la_segunda_espera(
        al_mover,
        _envio(e, e.norte, e.etapa_1, ("MAT-CEM", "10")),
        lambda: almacenes.conectar(e.ines, nueva, almacen),
    )

    assert envia.resultado().origen == almacen
    assert conecta.resultado() is True
    assert nueva in almacenes.obras(almacen)
    assert _existencias(e.norte) == (D("90"), D("50"))


@pytest.mark.parametrize("ida", [True, False], ids=["origen_primero", "destino_primero"])
def test_enviar_y_pasar_una_obra_del_origen_al_destino_no_se_traban(e, al_mover, ida):
    """Conectar toma los dos almacenes por pk: si el envío solo compartiera el del destino, cada
    uno esperaría al otro cuando el origen es el primero."""
    de, a = (e.etapa_1, e.norte) if ida else (e.norte, e.etapa_1)
    origen, destino = almacenes.de(de), almacenes.de(a)
    assert (origen.pk < destino.pk) is ida
    nueva = crear_obra("Alameda")
    compartir(de, nueva)

    envia, conecta = hilos.la_segunda_espera(
        al_mover,
        _envio(e, de, a, ("MAT-CEM", "10")),
        lambda: almacenes.conectar(e.ines, nueva, destino),
    )

    assert envia.resultado().origen == origen
    assert conecta.resultado() is True
    assert almacenes.de(nueva) == destino
    assert _existencias(de) == (D("90"), D("50"))


def test_el_envio_que_espera_a_separar_una_obra_del_destino_se_rechaza(e, al_cambiar_la_liga):
    destino = almacenes.de(e.etapa_1)

    separa, envia = hilos.la_segunda_espera(
        al_cambiar_la_liga,
        lambda: almacenes.separar(e.ines, e.etapa_2, destino),
        _envio(e, e.norte, e.etapa_2, ("MAT-CEM", "10")),
    )

    assert separa.resultado() is not None
    with pytest.raises(traspasos.TraspasoRechazado, match="ahora surte a Cumbres Etapa 1"):
        envia.resultado()
    assert not Traspaso.objects.exists()


def test_el_envio_que_espera_a_que_su_obra_se_separe_no_saca_lo_que_ya_no_es_suyo(
    e, al_cambiar_la_liga
):
    """Etapa 2 enviaba cemento que compró Etapa 1."""
    suyo = almacenes.de(e.etapa_1)

    separa, envia = hilos.la_segunda_espera(
        al_cambiar_la_liga,
        lambda: almacenes.separar(e.ines, e.etapa_2, suyo),
        _envio(e, e.etapa_2, e.norte, ("MAT-CEM", "10"), insumos_de=e.etapa_1),
    )

    assert separa.resultado() is not None
    with pytest.raises(traspasos.TraspasoRechazado, match="no es de Cumbres Etapa 2"):
        envia.resultado()
    assert _existencias(e.etapa_1) == (D("100"), D("50"))


def test_separar_la_obra_que_envia_espera_y_ya_tiene_historia(e, al_mover):
    suyo = almacenes.de(e.etapa_2)

    envia, separa = hilos.la_segunda_espera(
        al_mover,
        _envio(e, e.etapa_2, e.norte, ("MAT-CEM", "10")),
        lambda: almacenes.separar(e.ines, e.etapa_2, suyo),
    )

    envia.resultado()
    with pytest.raises(almacenes.AlmacenRechazado):
        separa.resultado()
    assert almacenes.de(e.etapa_2) == suyo
    assert _existencias(e.etapa_1) == (D("90"), D("50"))


# ───── Recibir dos veces ─────


def test_dos_que_reciben_a_la_vez_desde_dos_obras_lo_reciben_una_vez(e, al_mover):
    traspaso = _envio(e, e.norte, e.etapa_1, ("MAT-CEM", "10"))()
    (renglon,) = traspaso.renglones.all()
    otra_persona = crear_usuario("lupe")

    def recibe(quien, cantidad, nota=""):
        suyo = Traspaso.objects.get(pk=traspaso.pk)
        return lambda: traspasos.recibir(quien, suyo, {renglon: D(cantidad)}, nota=nota)

    uno, otro = hilos.la_segunda_espera(
        al_mover, recibe(e.tomas, "10"), recibe(otra_persona, "9", "Uno roto")
    )

    uno.resultado()
    with pytest.raises(traspasos.TraspasoRechazado, match="ya se recibió"):
        otro.resultado()
    assert _existencias(e.etapa_2) == (D("110"), D("50"))
    traspaso.refresh_from_db()
    assert (traspaso.recibido_por, traspaso.nota_de_recepcion) == (e.tomas, "")
