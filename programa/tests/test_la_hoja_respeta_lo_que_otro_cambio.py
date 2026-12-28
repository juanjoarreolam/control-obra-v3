"""La hoja del programa de un lote rechaza solo la partida que otra persona cambió, con sus 4
semanas, y no reescribe lo que no se tocó (spec #186, ticket #191).

Ana y Beto capturan el programa del Edificio 1, con «Cimentación», «Muros» y «Aplanado» sin
programa y en 0 % de avance. Beto abre la hoja, Ana guarda y Beto manda lo suyo sin recargar: el
formulario tal como se le pintó (`tests.envio`), con lo que eligió encima. Hoy es el martes
20/10/2026 (`conftest`): las semanas 1 a 4 son las del 26/10, 2/11, 9/11 y 16/11."""

import datetime
from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from avance.tests.utiles import edificio_1_con_diez, el_maistro
from compras.tests.utiles import arboleda
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import vigente
from programa.models import ActividadProgramada
from programa.tests.utiles import programado, programar, semana
from tests.elementos import elemento, elementos, mensajes, mensajes_con_su_nivel, texto
from tests.envio import lo_que_manda
from tests.fotos_de_avance import capturar_con_foto

pytestmark = pytest.mark.django_db

HOJA = "[data-hoja-del-programa]"
UNA = "1 partida cambió mientras capturabas: no se guardó. Vuelve a revisarla."
DOS = "2 partidas cambiaron mientras capturabas: no se guardaron. Vuelve a revisarlas."
GUARDADA = "Programa guardado: 1 actividad programada."
SIN_CAMBIOS = "El programa ya estaba así: no cambió nada."


def _campo(partida, n: int) -> str:
    return f"paso-{partida.pk}-{semana(n).isoformat()}"


def _tenia(partida, n: int) -> str:
    """El campo oculto con lo que mostraba esa semana al abrir."""
    return f"tenia-{partida.pk}-{semana(n).isoformat()}"


class Pestana:
    """La hoja abierta en el navegador de alguien: manda lo que se le pintó con lo que elige."""

    def __init__(self, usuario, url: str):
        self.cliente, self.url = Client(), url
        self.cliente.force_login(usuario)
        self.abrir()

    def abrir(self) -> None:
        self._pintar(self.cliente.get(self.url))

    def _pintar(self, respuesta) -> None:
        self.html, self.status = respuesta.text, respuesta.status_code
        self.datos = dict(lo_que_manda(self.html, HOJA))

    def elige(self, partida, **pasos: str) -> None:
        """`s1="75"`: el paso de la semana 1; «» es «—». Solo lo que la hoja ofrece."""
        for cual, paso in pasos.items():
            campo = _campo(partida, int(cual.removeprefix("s")))
            assert f'name="{campo}" value="{paso}"' in self.renglon(partida)
            self.datos[campo] = paso

    def guarda(self) -> None:
        self._pintar(self.cliente.post(self.url, self.datos, follow=True))

    def guarda_sin_lo_mostrado(self, **otros: str) -> None:
        """Como una hoja abierta antes de instalar esto: solo sus pasos."""
        datos = {c: v for c, v in self.datos.items() if c.startswith("paso-")}
        self._pintar(self.cliente.post(self.url, datos | otros, follow=True))

    def renglon(self, partida) -> str:
        return elemento(self.html, f"#partida-{partida.pk}")

    def ahora(self, partida) -> list[str]:
        """Lo que dice el renglón, semana por semana, de lo que hay ahora."""
        return [texto(marca) for marca in elementos(self.renglon(partida), "[data-cambio]")]

    def elegido(self, partida) -> list[str]:
        """El paso marcado en cada una de las 4 semanas."""
        return [self.datos[_campo(partida, n)] for n in range(1, 5)]

    def en_solo_lectura(self, partida) -> list[str]:
        """El paso de cada semana que el renglón pinta sin dejar elegirlo."""
        return [texto(paso) for paso in elementos(self.renglon(partida), "[data-paso]")]

    @property
    def mensajes(self) -> list[str]:
        return mensajes(self.html)

    @property
    def rechazo(self) -> str:
        return texto(elemento(self.html, "[data-rechazo]"))


@pytest.fixture
def h():
    obra = crear_obra()
    control = crear_usuario("control")
    asignar(control, "control-de-obra", obra)
    por_nombre = {
        p.renglon.descripcion: p for p in edificio_1_con_diez(obra, control, otras=("Aplanado",))
    }
    ana, beto = crear_usuario("ana"), crear_usuario("beto")
    for quien in (ana, beto):
        asignar(quien, "residente", obra)
    muros = por_nombre["Muros"]
    return SimpleNamespace(
        obra=obra,
        ana=ana,
        beto=beto,
        cimentacion=por_nombre["Cimentación"],
        muros=muros,
        aplanado=por_nombre["Aplanado"],
        presupuesto=muros.presupuesto,
        url=reverse("programa:lote", args=[muros.presupuesto.pk, muros.lote_id]),
    )


def _ana_programa(h, partida, n: int, paso: int | None) -> None:
    programar(h.ana, h.obra, partida, n, paso)


def _ana_captura(h, archivos_en_memoria, partida, avance: int, motivo: str = "") -> None:
    capturar_con_foto(
        archivos_en_memoria,
        h.ana,
        h.obra,
        [partida],
        avance,
        maistro=el_maistro(h.obra),
        motivo=motivo,
    )


# ───────────── La partida que otro cambió se rechaza y las demás se guardan ─────────────


def test_la_partida_que_otro_cambio_se_rechaza_con_sus_4_semanas_y_la_otra_se_guarda(h):
    beto = Pestana(h.beto, h.url)
    _ana_programa(h, h.cimentacion, 1, 75)

    beto.elige(h.cimentacion, s2="50")
    beto.elige(h.muros, s1="25")
    beto.guarda()

    assert programado(h.muros) == {1: 25}
    assert programado(h.cimentacion) == {1: 75}
    assert mensajes_con_su_nivel(beto.html) == [(UNA, "warning"), (GUARDADA, "success")]
    assert beto.ahora(h.cimentacion) == ["ahora dice 75 %"] + ["ahora sin actividad"] * 3
    assert beto.ahora(h.muros) == []


def test_dos_partidas_que_otro_cambio_se_cuentan_y_la_tercera_se_guarda(h):
    beto = Pestana(h.beto, h.url)
    _ana_programa(h, h.cimentacion, 1, 75)
    _ana_programa(h, h.muros, 1, 50)

    beto.elige(h.cimentacion, s1="100")
    beto.elige(h.muros, s1="25")
    beto.elige(h.aplanado, s1="25")
    beto.guarda()

    assert beto.mensajes == [DOS, GUARDADA]
    assert programado(h.cimentacion) == {1: 75}
    assert programado(h.muros) == {1: 50}
    assert programado(h.aplanado) == {1: 25}


def test_si_nada_se_guardo_sale_solo_el_aviso(h):
    beto = Pestana(h.beto, h.url)
    _ana_programa(h, h.cimentacion, 1, 75)
    _ana_programa(h, h.muros, 1, 50)

    beto.elige(h.cimentacion, s1="100")
    beto.elige(h.muros, s1="25")
    beto.guarda()

    assert beto.mensajes == [DOS]
    assert programado(h.cimentacion) == {1: 75}
    assert programado(h.muros) == {1: 50}


def test_la_que_otro_quito_no_se_vuelve_a_programar(h):
    _ana_programa(h, h.cimentacion, 1, 75)
    beto = Pestana(h.beto, h.url)
    _ana_programa(h, h.cimentacion, 1, None)

    beto.elige(h.cimentacion, s1="50")
    beto.guarda()

    assert programado(h.cimentacion) == {}
    assert beto.mensajes == [UNA]
    assert beto.ahora(h.cimentacion)[0] == "ahora sin actividad"


def test_lo_de_ahora_se_dice_aunque_la_celda_ya_no_se_edite(h, archivos_en_memoria):
    """La partida llegó al 100 % y otro le quitó lo programado: su renglón vuelve en solo lectura,
    y aun así dice qué cambió. Lo que Beto eligió no se pinta: se leería como lo programado."""
    _ana_programa(h, h.cimentacion, 1, 75)
    beto = Pestana(h.beto, h.url)
    _ana_programa(h, h.cimentacion, 1, None)
    _ana_captura(h, archivos_en_memoria, h.cimentacion, 100)

    beto.elige(h.cimentacion, s1="100")
    beto.guarda()

    assert beto.mensajes == [UNA]
    assert beto.ahora(h.cimentacion) == ["ahora sin actividad"] * 4
    assert beto.en_solo_lectura(h.cimentacion) == ["—"] * 4
    assert _campo(h.cimentacion, 1) not in beto.datos
    assert _campo(h.muros, 1) in beto.datos  # control: la otra sí se edita


def test_la_semana_que_no_se_podia_elegir_tambien_cuenta(h, archivos_en_memoria):
    """Al 100 % la hoja solo deja quitar la semana 1, pero las otras tres mandan también lo que
    mostraban. Ana baja el avance y programa la 2: la partida ya no es la que Beto vio."""
    _ana_programa(h, h.cimentacion, 1, 75)
    _ana_captura(h, archivos_en_memoria, h.cimentacion, 100)
    beto = Pestana(h.beto, h.url)
    assert _campo(h.cimentacion, 2) not in beto.datos
    _ana_captura(h, archivos_en_memoria, h.cimentacion, 50, motivo="Era 50")
    _ana_programa(h, h.cimentacion, 2, 100)

    beto.elige(h.cimentacion, s1="")
    beto.guarda()

    assert beto.mensajes == [UNA]
    assert programado(h.cimentacion) == {1: 75, 2: 100}
    assert beto.ahora(h.cimentacion)[:2] == ["ahora dice 75 %", "ahora dice 100 %"]


# ───────────── Lo que la persona no tocó se queda como está ahora ─────────────


def test_lo_que_no_toco_se_queda_con_lo_que_otro_programo(h):
    beto = Pestana(h.beto, h.url)
    _ana_programa(h, h.cimentacion, 1, 75)

    beto.elige(h.muros, s1="25")
    beto.guarda()

    assert programado(h.cimentacion) == {1: 75}
    assert programado(h.muros) == {1: 25}
    assert beto.mensajes == [GUARDADA]


def test_lo_que_no_toco_no_revive_lo_que_otro_quito(h):
    _ana_programa(h, h.cimentacion, 1, 75)
    beto = Pestana(h.beto, h.url)
    _ana_programa(h, h.cimentacion, 1, None)

    beto.elige(h.muros, s1="25")
    beto.guarda()

    assert programado(h.cimentacion) == {}
    assert programado(h.muros) == {1: 25}
    assert beto.mensajes == [GUARDADA]


def test_lo_que_no_toco_al_100_no_choca_con_lo_que_otro_quito(h, archivos_en_memoria):
    """La partida al 100 % solo ofrece la semana con actividad: las otras mandan lo que mostraban y
    ningún paso, y con eso basta para saber que Beto no la tocó."""
    _ana_programa(h, h.cimentacion, 1, 75)
    _ana_captura(h, archivos_en_memoria, h.cimentacion, 100)
    beto = Pestana(h.beto, h.url)
    assert _tenia(h.cimentacion, 2) in beto.datos
    assert _campo(h.cimentacion, 2) not in beto.datos
    _ana_programa(h, h.cimentacion, 1, None)

    beto.elige(h.muros, s1="25")
    beto.guarda()

    assert beto.mensajes == [GUARDADA]
    assert programado(h.cimentacion) == {}
    assert programado(h.muros) == {1: 25}


def test_quitar_lo_de_una_partida_al_100_no_choca_si_nadie_la_cambio(h, archivos_en_memoria):
    _ana_programa(h, h.cimentacion, 1, 75)
    _ana_captura(h, archivos_en_memoria, h.cimentacion, 100)
    beto = Pestana(h.beto, h.url)

    beto.elige(h.cimentacion, s1="")
    beto.guarda()

    assert beto.mensajes == ["Programa guardado: 1 quitada."]
    assert programado(h.cimentacion) == {}


def test_guardar_sin_tocar_nada_no_cambia_nada_ni_a_quien_lo_capturo(h):
    beto = Pestana(h.beto, h.url)
    _ana_programa(h, h.cimentacion, 1, 75)

    beto.guarda()

    assert beto.mensajes == [SIN_CAMBIOS]
    assert programado(h.cimentacion) == {1: 75}
    assert ActividadProgramada.objects.get(partida=h.cimentacion).capturada_por == h.ana


def test_la_semana_que_se_congelo_con_la_hoja_abierta_no_estorba_a_lo_demas(h, time_machine):
    """La hoja se abrió la semana pasada y otro programó la semana que ya empezó: Beto no la tocó,
    así que no se le rechaza por ella."""
    beto = Pestana(h.beto, h.url)
    _ana_programa(h, h.cimentacion, 1, 75)
    time_machine.move_to(datetime.datetime(2026, 10, 27, 15, tzinfo=datetime.UTC), tick=False)
    beto.cliente.force_login(h.beto)

    beto.elige(h.muros, s2="25")
    beto.guarda()

    assert beto.mensajes == [GUARDADA]
    assert programado(h.muros) == {2: 25}
    assert programado(h.cimentacion) == {1: 75}


# ───────────── Lo mismo que ya dice ahora ─────────────


def test_si_llega_igual_a_lo_guardado_ahora_no_hay_aviso(h):
    beto = Pestana(h.beto, h.url)
    _ana_programa(h, h.cimentacion, 1, 75)

    beto.elige(h.cimentacion, s1="75")
    beto.guarda()

    assert beto.mensajes == [SIN_CAMBIOS]
    assert programado(h.cimentacion) == {1: 75}


def test_con_una_semana_distinta_se_rechaza_la_partida_entera(h):
    beto = Pestana(h.beto, h.url)
    _ana_programa(h, h.cimentacion, 1, 75)

    beto.elige(h.cimentacion, s1="75", s2="100")
    beto.guarda()

    assert beto.mensajes == [UNA]
    assert programado(h.cimentacion) == {1: 75}


# ───────────── Lo que vuelve y lo que gana al reenviar ─────────────


def test_la_rechazada_vuelve_con_lo_escrito_y_lo_no_tocado_con_lo_de_ahora(h):
    beto = Pestana(h.beto, h.url)
    _ana_programa(h, h.cimentacion, 1, 75)
    beto.elige(h.cimentacion, s2="100")
    beto.guarda()

    assert programado(h.cimentacion) == {1: 75}
    assert beto.elegido(h.cimentacion) == ["75", "100", "", ""]
    assert beto.ahora(h.cimentacion)[0] == "ahora dice 75 %"

    beto.guarda()

    assert programado(h.cimentacion) == {1: 75, 2: 100}
    assert beto.mensajes == [GUARDADA]


def test_si_otro_la_vuelve_a_cambiar_se_rechaza_otra_vez(h):
    beto = Pestana(h.beto, h.url)
    _ana_programa(h, h.cimentacion, 1, 75)
    beto.elige(h.cimentacion, s2="100")
    beto.guarda()
    _ana_programa(h, h.cimentacion, 1, 50)

    beto.guarda()

    assert beto.mensajes == [UNA]
    assert beto.ahora(h.cimentacion)[0] == "ahora dice 50 %"
    assert programado(h.cimentacion) == {1: 50}


def test_lo_que_ese_envio_si_guardo_ya_es_lo_mostrado(h):
    beto = Pestana(h.beto, h.url)
    _ana_programa(h, h.cimentacion, 1, 75)
    beto.elige(h.cimentacion, s2="100")
    beto.elige(h.muros, s1="25")
    beto.guarda()
    assert beto.elegido(h.muros) == ["25", "", "", ""]
    _ana_programa(h, h.muros, 1, 50)

    beto.guarda()

    assert programado(h.muros) == {1: 50}
    assert beto.mensajes == [GUARDADA]  # la semana 2 de Cimentación
    assert programado(h.cimentacion) == {1: 75, 2: 100}


def test_lo_que_ya_decia_lo_mismo_tambien_pasa_a_ser_lo_mostrado(h):
    """Beto puso en Muros lo mismo que Ana, junto con una que chocó: Muros vuelve con lo de ahora,
    así que al reenviar no la tocó y queda lo que Ana le puso después."""
    beto = Pestana(h.beto, h.url)
    _ana_programa(h, h.cimentacion, 1, 75)
    _ana_programa(h, h.muros, 1, 25)
    beto.elige(h.cimentacion, s2="100")
    beto.elige(h.muros, s1="25")
    beto.guarda()
    assert beto.mensajes == [UNA]
    assert beto.elegido(h.muros) == ["25", "", "", ""]
    _ana_programa(h, h.muros, 1, 50)

    beto.guarda()

    assert beto.mensajes == [GUARDADA]  # la semana 2 de Cimentación
    assert programado(h.muros) == {1: 50}
    assert programado(h.cimentacion) == {1: 75, 2: 100}


def test_la_partida_que_no_venia_en_el_envio_vuelve_con_lo_de_ahora(h):
    """Como si control de obra hubiera agregado Aplanado al lote con la hoja ya abierta: el envío no
    trae nada de ella. Si otra choca, Aplanado sale por primera vez, con lo que muestra: lo que Ana
    le programa después no se borra al reenviar."""
    beto = Pestana(h.beto, h.url)
    for n in range(1, 5):
        del beto.datos[_campo(h.aplanado, n)], beto.datos[_tenia(h.aplanado, n)]
    _ana_programa(h, h.cimentacion, 1, 75)
    beto.elige(h.cimentacion, s2="100")
    beto.guarda()
    assert beto.mensajes == [UNA]
    _ana_programa(h, h.aplanado, 1, 25)

    beto.guarda()

    assert beto.mensajes == [GUARDADA]
    assert programado(h.aplanado) == {1: 25}
    assert programado(h.cimentacion) == {1: 75, 2: 100}


def test_lo_que_no_toco_sigue_sin_tocarse_despues_de_un_rechazo(h):
    """Aplanado, que Beto nunca tocó, vuelve como se le mostró: al reenviar no pisa a Ana, que lo
    programó antes del primer envío y lo cambió después."""
    beto = Pestana(h.beto, h.url)
    _ana_programa(h, h.cimentacion, 1, 75)
    _ana_programa(h, h.aplanado, 1, 50)
    beto.elige(h.cimentacion, s2="100")
    beto.guarda()
    _ana_programa(h, h.aplanado, 1, 25)

    beto.guarda()

    assert beto.mensajes == [GUARDADA]
    assert programado(h.aplanado) == {1: 25}
    assert programado(h.cimentacion) == {1: 75, 2: 100}


# ───────────── Los errores propios ─────────────


def test_un_error_propio_sigue_sin_guardar_nada(h):
    beto = Pestana(h.beto, h.url)

    beto.elige(h.cimentacion, s1="100")
    beto.elige(h.muros, s1="50", s2="25")
    beto.guarda()

    assert "«Muros" in beto.rechazo and "el programa no baja de una semana a otra" in beto.rechazo
    assert programado(h.cimentacion) == programado(h.muros) == {}


def test_corregido_el_error_lo_que_no_toco_sigue_siendo_de_quien_lo_cambio(h):
    beto = Pestana(h.beto, h.url)
    _ana_programa(h, h.cimentacion, 1, 75)
    beto.elige(h.muros, s1="50", s2="25")
    beto.guarda()
    assert "el programa no baja de una semana a otra" in beto.rechazo
    assert programado(h.muros) == {}

    beto.elige(h.muros, s2="75")
    beto.guarda()

    assert programado(h.muros) == {1: 50, 2: 75}
    assert programado(h.cimentacion) == {1: 75}
    assert beto.mensajes == ["Programa guardado: 2 actividades programadas."]


def test_la_partida_en_conflicto_no_se_rechaza_por_sus_propios_valores(h):
    beto = Pestana(h.beto, h.url)
    _ana_programa(h, h.cimentacion, 1, 100)

    beto.elige(h.cimentacion, s1="75", s2="50")
    beto.elige(h.muros, s1="25")
    beto.guarda()

    assert programado(h.muros) == {1: 25}
    assert programado(h.cimentacion) == {1: 100}
    assert beto.mensajes == [UNA, GUARDADA]
    assert "data-rechazo" not in beto.html


def test_un_error_propio_no_se_traga_el_conflicto_de_otra_partida(h):
    """Con el error de Muros la pantalla no dice que Cimentación cambió: al corregirlo, lo dice."""
    beto = Pestana(h.beto, h.url)
    _ana_programa(h, h.cimentacion, 1, 75)
    beto.elige(h.cimentacion, s1="50")
    beto.elige(h.muros, s1="50", s2="25")
    beto.guarda()
    assert "«Muros" in beto.rechazo and "«Cimentación" not in beto.rechazo
    assert programado(h.muros) == {}
    assert programado(h.cimentacion) == {1: 75}
    assert beto.ahora(h.cimentacion) == []

    beto.elige(h.muros, s2="75")
    beto.guarda()

    assert programado(h.muros) == {1: 50, 2: 75}
    assert programado(h.cimentacion) == {1: 75}
    assert beto.mensajes == [UNA, "Programa guardado: 2 actividades programadas."]
    assert beto.ahora(h.cimentacion)[0] == "ahora dice 75 %"


def test_si_ya_se_le_habia_dicho_gana_lo_suyo_aunque_despues_se_equivoque_en_otra(h):
    beto = Pestana(h.beto, h.url)
    _ana_programa(h, h.cimentacion, 1, 75)
    beto.elige(h.cimentacion, s1="50")
    beto.guarda()
    assert beto.ahora(h.cimentacion)[0] == "ahora dice 75 %"
    beto.elige(h.muros, s1="50", s2="25")
    beto.guarda()
    assert "«Muros" in beto.rechazo

    beto.elige(h.muros, s2="75")
    beto.guarda()

    assert programado(h.cimentacion) == {1: 50}
    assert programado(h.muros) == {1: 50, 2: 75}


# ───────────── Lo que no manda lo mostrado ─────────────


def _en_varios_lotes(h, **pasos: str) -> None:
    """Ana programa el Edificio 1 en la semana 1 desde «Programar en varios lotes»."""
    ana = Client()
    ana.force_login(h.ana)
    datos = {"lote": h.muros.lote_id, "semana": semana(1).isoformat()}
    datos |= {
        f"paso-{vigente.posicion(getattr(h, nombre)).clave}": paso for nombre, paso in pasos.items()
    }
    respuesta = ana.post(reverse("programa:en_masa", args=[h.presupuesto.pk]), datos)
    assert respuesta.status_code == 302


def test_lo_programado_en_varios_lotes_choca_con_la_hoja_abierta_de_antes(h):
    beto = Pestana(h.beto, h.url)
    _en_varios_lotes(h, cimentacion="75")

    beto.elige(h.cimentacion, s1="50")
    beto.guarda()

    assert programado(h.cimentacion) == {1: 75}
    assert beto.mensajes == [UNA]
    assert beto.ahora(h.cimentacion)[0] == "ahora dice 75 %"


def test_en_varios_lotes_la_raya_sigue_sin_tocar_lo_guardado(h):
    _ana_programa(h, h.cimentacion, 1, 75)

    _en_varios_lotes(h, cimentacion="", muros="25")

    assert programado(h.cimentacion) == {1: 75}
    assert programado(h.muros) == {1: 25}  # control


def test_una_hoja_abierta_antes_de_instalar_esto_se_guarda_como_llega(h):
    beto = Pestana(h.beto, h.url)
    beto.elige(h.muros, s1="25")

    beto.guarda_sin_lo_mostrado()

    assert programado(h.muros) == {1: 25}
    assert beto.mensajes == [GUARDADA]


@pytest.mark.parametrize("ilegible", ["abc", "-1", "33", "25,50"])
def test_lo_mostrado_que_no_se_lee_no_estorba(h, ilegible):
    """Otro ya la cambió: leído como «sin actividad», la rechazaría."""
    beto = Pestana(h.beto, h.url)
    _ana_programa(h, h.muros, 1, 50)
    beto.elige(h.muros, s1="25")
    ocultos = [campo for campo in beto.datos if campo.startswith(f"tenia-{h.muros.pk}-")]
    assert len(ocultos) == 4

    beto.guarda_sin_lo_mostrado(**dict.fromkeys(ocultos, ilegible))

    assert programado(h.muros) == {1: 25}
    assert beto.mensajes == [GUARDADA]


def test_si_solo_una_semana_no_se_lee_vale_lo_de_ahora(h):
    """Leída como «sin actividad», la partida parecería cambiada por otro y nadie la tocó."""
    _ana_programa(h, h.muros, 1, 50)
    beto = Pestana(h.beto, h.url)
    assert beto.datos[_tenia(h.muros, 1)] == "50"
    beto.datos[_tenia(h.muros, 1)] = "abc"

    beto.elige(h.muros, s2="100")
    beto.guarda()

    assert beto.mensajes == [GUARDADA]
    assert programado(h.muros) == {1: 50, 2: 100}


def test_un_presupuesto_sin_lotes_se_porta_igual():
    g = arboleda(nivel_de_lotificacion=None)
    una, otra = vigente.partidas(g.presupuesto)[:2]
    beto = Pestana(g.residente, reverse("programa:presupuesto", args=[g.presupuesto.pk]))
    programar(g.direccion, g.obra, una, 1, 75)

    beto.elige(una, s1="50")
    beto.elige(otra, s1="25")
    beto.guarda()

    assert programado(una, lote=None) == {1: 75}
    assert programado(otra, lote=None) == {1: 25}
    assert beto.mensajes == [UNA, GUARDADA]
    assert beto.ahora(una)[0] == "ahora dice 75 %"
    assert beto.ahora(otra) == []
