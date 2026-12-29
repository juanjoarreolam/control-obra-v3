"""Dar de alta una clave al sacarla, a la vez que otra salida, que una publicación de la misma obra
o que quien conecta y separa obras, con el arnés de hilos (ADR 0010; spec #210, ticket #214).

Cumbres Etapa 1 tiene 500 tabiques (MAT-TAB) en el almacén que surte también a Cumbres Etapa 2, que
no tiene la clave. Dos salidas de 6 bultos con 10, desde las dos obras:
`test_almacen_de_varias_obras_a_la_vez.py`."""

from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from django.db import IntegrityError

from almacen import almacenes, claves, libro, salidas
from almacen.models import Salida
from almacen.tests.almacen_comun import compartir
from almacen.tests.test_libro import _insumo
from almacen.tests.test_salidas import obra_con_almacen
from cuentas import historial
from obras.tests.utiles import crear_administrador, crear_obra
from presupuesto import lotificacion, publicacion
from presupuesto.models import Insumo
from presupuesto.tests.utiles import administrador_que_publica, con_tabique_en_la_explosion
from tests import hilos

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

TABIQUE = "MAT-TAB"


@pytest.fixture
def c():
    una = obra_con_almacen("Cumbres Etapa 1", con_tabique_en_la_explosion())
    otra = obra_con_almacen("Cumbres Etapa 2")
    compartir(una.obra, otra.obra)
    return SimpleNamespace(una=una, otra=otra, tabique=una.entra(TABIQUE, "500", costo="4"))


@pytest.fixture
def al_dar_de_alta(monkeypatch):
    """La salida, ya con la clave dada de alta y sin confirmar."""
    return hilos.detener(monkeypatch, claves, "dar_de_alta")


def _saca(c, cantidad: str, edificio: int = 1):
    """La salida de tabique de Etapa 2 a Muros de `edificio`, con el insumo de Etapa 1."""
    partida = c.otra.muros(edificio)
    return lambda: salidas.registrar(
        c.otra.almacenista,
        c.tabique,
        partida,
        D(cantidad),
        obra=c.otra.obra,
        recibe="Don Chuy",
    )


def _los_de_etapa_2(c) -> list[Insumo]:
    return list(Insumo.objects.filter(obra=c.otra.obra, clave=TABIQUE))


# ───── Contra otra salida ─────


def test_dos_salidas_que_dan_de_alta_la_misma_clave_dejan_un_solo_insumo(c, al_dar_de_alta):
    una, otra = hilos.la_segunda_espera(al_dar_de_alta, _saca(c, "40"), _saca(c, "30", 2))

    registradas = [una.resultado(), otra.resultado()]
    (suyo,) = _los_de_etapa_2(c)
    assert [s.insumo for s in registradas] == [suyo, suyo]
    assert libro.existencia(c.tabique) == D("430")


def test_si_la_que_la_dio_de_alta_deja_menos_de_lo_que_saca_la_otra_se_rechaza(c, al_dar_de_alta):
    una, otra = hilos.la_segunda_espera(al_dar_de_alta, _saca(c, "300"), _saca(c, "201", 2))

    una.resultado()
    with pytest.raises(libro.MovimientoRechazado, match="hay 200 pza"):
        otra.resultado()
    assert libro.existencia(c.tabique) == D("200")
    assert len(_los_de_etapa_2(c)) == 1


def test_si_la_que_la_daba_de_alta_se_rechaza_la_otra_la_da_de_alta(c, al_dar_de_alta):
    una, otra = hilos.la_segunda_espera(al_dar_de_alta, _saca(c, "501"), _saca(c, "40", 2))

    with pytest.raises(libro.MovimientoRechazado, match="hay 500 pza"):
        una.resultado()
    assert otra.resultado().insumo == _los_de_etapa_2(c)[0]
    assert libro.existencia(c.tabique) == D("460")


# ───── Contra publicar en la obra un presupuesto con esa clave ─────


def _publica(c, unidad: str = "pza"):
    """La versión siguiente del presupuesto de Etapa 2, que trae el tabique en `unidad`."""
    admin = administrador_que_publica()
    archivo = publicacion.subir(
        admin, c.otra.obra, "etapa-2.presupuesto.json.gz", con_tabique_en_la_explosion(unidad)
    )
    return lambda: publicacion.publicar(admin, archivo, presupuesto=c.otra.presupuesto)


def test_la_salida_que_espera_a_la_publicacion_saca_el_insumo_que_ella_trajo(c, monkeypatch):
    # La publicación, ya con los insumos escritos y sin confirmar.
    ya_escribio = hilos.detener(monkeypatch, lotificacion, "que_vuelven")

    publica, sale = hilos.la_segunda_espera(ya_escribio, _publica(c), _saca(c, "40"))

    publica.resultado()
    salida = sale.resultado()
    assert [salida.insumo] == _los_de_etapa_2(c)
    assert not salida.fuera_de_explosion  # ya está en la explosión de su partida, con 40
    assert libro.existencia(c.tabique) == D("460")


def test_si_la_publicacion_la_trajo_en_otra_unidad_la_salida_se_rechaza(c, monkeypatch):
    ya_escribio = hilos.detener(monkeypatch, lotificacion, "que_vuelven")

    publica, sale = hilos.la_segunda_espera(ya_escribio, _publica(c, "millar"), _saca(c, "40"))

    publica.resultado()
    with pytest.raises(
        salidas.SalidaRechazada, match="en millar en Cumbres Etapa 2 y en pza en Cumbres Etapa 1"
    ):
        sale.resultado()
    assert not Salida.objects.exists()
    assert libro.existencia(c.tabique) == D("500")


def _publica_en_etapa_1(c, **cambios):
    """La versión siguiente del presupuesto de Etapa 1, con el tabique cambiado."""
    admin = administrador_que_publica()
    contenido = con_tabique_en_la_explosion(**cambios)
    archivo = publicacion.subir(admin, c.una.obra, "etapa-1.presupuesto.json.gz", contenido)
    resoluciones = {TABIQUE: publicacion.TOMAR_LA_DEL_ARCHIVO}  # si le cambia la unidad
    return lambda: publicacion.publicar(
        admin, archivo, presupuesto=c.una.presupuesto, resoluciones=resoluciones
    )


def test_la_salida_que_espera_a_la_publicacion_de_la_otra_obra_copia_el_insumo_ya_cambiado(
    c, monkeypatch
):
    ya_escribio = hilos.detener(monkeypatch, lotificacion, "que_vuelven")
    publica_etapa_1 = _publica_en_etapa_1(c, descripcion="Tabique nuevo", costo="9")

    publica, sale = hilos.la_segunda_espera(ya_escribio, publica_etapa_1, _saca(c, "40"))

    publica.resultado()
    suyo = sale.resultado().insumo
    assert [suyo] == _los_de_etapa_2(c)
    assert (suyo.descripcion, suyo.costo) == ("Tabique nuevo", D("9"))
    assert libro.existencia(c.tabique) == D("460")


def test_si_la_publicacion_de_la_otra_obra_le_cambio_la_unidad_la_salida_se_rechaza(c, monkeypatch):
    """Los 40 se escribieron en piezas: no salen como 40 millares."""
    ya_escribio = hilos.detener(monkeypatch, lotificacion, "que_vuelven")
    publica_etapa_1 = _publica_en_etapa_1(c, unidad="millar")

    publica, sale = hilos.la_segunda_espera(ya_escribio, publica_etapa_1, _saca(c, "40"))

    publica.resultado()
    with pytest.raises(salidas.SalidaRechazada, match="en millar en Cumbres Etapa 1"):
        sale.resultado()
    assert _los_de_etapa_2(c) == []
    assert not Salida.objects.exists()


@pytest.mark.xfail(
    raises=IntegrityError,
    strict=True,
    reason="Publicar todavía no toma el almacén de su obra antes de leer sus insumos: es del #218. "
    "Al entrar, se quita esta marca.",
)
def test_la_publicacion_que_espera_a_la_salida_toma_la_clave_que_dio_de_alta(c, al_dar_de_alta):
    sale, publica = hilos.la_segunda_espera(al_dar_de_alta, _saca(c, "40"), _publica(c))

    salida = sale.resultado()
    publica.resultado()
    assert [salida.insumo] == _los_de_etapa_2(c)


# ───── Contra conectar y separar obras ─────


@pytest.fixture
def al_conectar(monkeypatch):
    """Conectar o separar, ya con la liga cambiada y sin confirmar."""
    return hilos.detener(monkeypatch, historial, "registrar")


def test_conectar_una_obra_espera_a_la_salida_que_da_de_alta_la_clave(c, al_dar_de_alta):
    """La salida no toca a la tercera obra: la detiene su almacén, para que nadie entre con la clave
    en otra unidad mientras la compara."""
    ines, cumbres = crear_administrador("ines"), almacenes.de(c.una.obra)
    tercera = crear_obra("Cumbres Etapa 3")
    _insumo(tercera, TABIQUE, unidad="millar")

    sale, conecta = hilos.la_segunda_espera(
        al_dar_de_alta, _saca(c, "40"), lambda: almacenes.conectar(ines, tercera, cumbres)
    )

    sale.resultado()
    with pytest.raises(almacenes.AlmacenRechazado) as rechazo:
        conecta.resultado()
    assert str(rechazo.value) == (
        "MAT-TAB está en pza en Cumbres Etapa 1 y en millar en Cumbres Etapa 3."
    )
    assert almacenes.de(tercera) != cumbres


def test_la_salida_que_espera_a_que_separen_su_obra_se_rechaza_sin_dar_de_alta_la_clave(
    c, al_conectar
):
    ines, cumbres = crear_administrador("ines"), almacenes.de(c.una.obra)

    separa, sale = hilos.la_segunda_espera(
        al_conectar, lambda: almacenes.separar(ines, c.otra.obra, cumbres), _saca(c, "40")
    )

    assert separa.resultado() is not None
    with pytest.raises(salidas.SalidaRechazada, match="no es del almacén de Cumbres Etapa 2"):
        sale.resultado()
    assert _los_de_etapa_2(c) == []
    assert libro.existencia(c.tabique) == D("500")


def test_la_salida_que_espera_a_que_conecten_su_obra_saca_de_lo_comun(c, al_conectar):
    ines, cumbres = crear_administrador("ines"), almacenes.de(c.una.obra)
    almacenes.separar(ines, c.otra.obra, cumbres)

    conecta, sale = hilos.la_segunda_espera(
        al_conectar, lambda: almacenes.conectar(ines, c.otra.obra, cumbres), _saca(c, "40")
    )

    assert conecta.resultado() is True
    assert [sale.resultado().insumo] == _los_de_etapa_2(c)
    assert libro.existencia(c.tabique) == D("460")
