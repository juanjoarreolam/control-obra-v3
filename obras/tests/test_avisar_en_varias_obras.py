"""Un aviso de lo que es de varias obras (`avisos.avisar_en`; spec #210, ticket #215): a cada quien
le llega una sola vez, por una obra suya y con la liga de esa.

Lo de `g` es de Cumbres Etapa 1 (la del documento) y Cumbres Etapa 2. «Autoriza» es quien puede
`AUTORIZAR_AJUSTES`; la pantalla de la liga la abre quien ve ajustes."""

from types import SimpleNamespace

import pytest

from cuentas.acciones import Accion
from cuentas.permisos import tiene
from obras import avisos
from obras.models import Aviso
from obras.tests.utiles import avisos_de, con_rol, crear_administrador, crear_obra, crear_usuario

pytestmark = pytest.mark.django_db

AUTORIZA = Accion.AUTORIZAR_AJUSTES
VE = Accion.VER_AJUSTES
TEXTO = "Falta cemento"


@pytest.fixture
def g():
    admin = crear_administrador("ines")
    uno, dos = crear_obra("Cumbres Etapa 1"), crear_obra("Cumbres Etapa 2")

    def quien(nombre, **donde):
        usuario = crear_usuario(nombre)
        for obra, permisos in donde.items():
            con_rol(admin, usuario, {"uno": uno, "dos": dos}[obra], *permisos)
        return usuario

    return SimpleNamespace(admin=admin, uno=uno, dos=dos, quien=quien)


def _avisa(g, **datos):
    datos = {"a_quienes_puedan": [AUTORIZA], "enlace": lambda o: f"/{o.pk}/"} | datos
    avisos.avisar_en([g.uno, g.dos], TEXTO, abre=lambda u, o: tiene(u, VE, o), **datos)


def _recibio(usuario) -> list[tuple]:
    """(obra, liga) de cada aviso."""
    return [
        (r.aviso.obra, r.aviso.enlace)
        for r in avisos.bandeja(usuario).select_related("aviso__obra")
    ]


def test_a_quien_puede_en_las_dos_le_llega_una_vez_por_la_primera(g):
    en_las_dos = g.quien("raul", uno=[AUTORIZA, VE], dos=[AUTORIZA, VE])
    solo_en_la_dos = g.quien("rosa", dos=[AUTORIZA, VE])
    no_autoriza = g.quien("ve", uno=[VE], dos=[VE])

    _avisa(g)

    assert _recibio(en_las_dos) == [(g.uno, f"/{g.uno.pk}/")]
    assert _recibio(solo_en_la_dos) == [(g.dos, f"/{g.dos.pk}/")]
    assert _recibio(no_autoriza) == []


def test_le_llega_por_la_que_abre_y_si_no_abre_ninguna_sin_liga(g):
    abre_la_dos = g.quien("raul", uno=[AUTORIZA], dos=[AUTORIZA, VE])
    no_abre = g.quien("rosa", dos=[AUTORIZA])

    _avisa(g)

    assert _recibio(abre_la_dos) == [(g.dos, f"/{g.dos.pk}/")]
    assert _recibio(no_abre) == [(g.dos, "")]


def test_a_una_persona_concreta_le_llega_por_una_obra_que_ve(g):
    """Aunque ya no pueda lo que hizo: basta que vea la obra; primero, donde abre la pantalla."""
    solo_ve_la_dos = g.quien("ana", dos=[Accion.VER_ALMACEN])
    abre_la_dos = g.quien("beto", uno=[Accion.VER_ALMACEN], dos=[VE])
    # También autoriza: no lo recibe dos veces.
    autoriza = g.quien("raul", uno=[AUTORIZA, VE], dos=[AUTORIZA, VE])

    _avisa(g, a=[solo_ve_la_dos, abre_la_dos, autoriza])

    assert _recibio(solo_ve_la_dos) == [(g.dos, "")]
    assert _recibio(abre_la_dos) == [(g.dos, f"/{g.dos.pk}/")]
    assert _recibio(autoriza) == [(g.uno, f"/{g.uno.pk}/")]


def test_a_una_persona_concreta_que_ya_no_ve_ninguna_le_queda_por_la_primera(g):
    ya_no_ve = g.quien("ana")
    ve = g.quien("beto", dos=[VE])

    _avisa(g, a=[ya_no_ve, ve])

    assert _recibio(ve) == [(g.dos, f"/{g.dos.pk}/")]  # control
    assert _recibio(ya_no_ve) == []  # sin rol, su bandeja no lo enseña
    con_rol(g.admin, ya_no_ve, g.uno, VE)
    assert _recibio(ya_no_ve) == [(g.uno, "")]


def test_quien_lo_hizo_no_se_avisa_y_sin_a_quien_no_queda_nada(g):
    raul = g.quien("raul", uno=[AUTORIZA, VE])

    _avisa(g, a=[raul], de=raul)
    assert not Aviso.objects.exists()

    _avisa(g, a=[raul])
    assert avisos_de(raul) == [(TEXTO, f"/{g.uno.pk}/")]


def test_solo_a_personas_concretas_no_avisa_a_nadie_mas(g):
    raul = g.quien("raul", uno=[AUTORIZA, VE])
    rosa = g.quien("rosa", dos=[AUTORIZA, VE])

    _avisa(g, a=[rosa], a_quienes_puedan=())

    assert _recibio(raul) == []
    assert _recibio(rosa) == [(g.dos, f"/{g.dos.pk}/")]


def test_una_liga_sin_su_pregunta_no_se_emite(g):
    with pytest.raises(ValueError, match="abre"):
        avisos.avisar_en([g.uno], TEXTO, a_quienes_puedan=[AUTORIZA], enlace=lambda o: "/")
