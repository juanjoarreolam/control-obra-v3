"""El saldo inicial de avance que dos personas abren a la vez (#192, spec #186): guardar deja como
está la partida que la persona no tocó, y si otra cambió una que ella también cambió, se rechaza
solo esa y su renglón dice lo que dice ahora. Cada pantalla manda el formulario tal como se pintó al
abrirla.

Datos (`e`): tres edificios, un lote cada uno, con Cimentación, Muros y Aplanado, en ese orden y sin
medida. El Edificio 1 está en 50 %, 25 % y 0 %; el 2, en 0 %; el 3 no se ha guardado. Ana y Beto son
de control de obra. `mide` le da a Muros del Edificio 2 su medida del avance."""

import re
from dataclasses import dataclass
from decimal import Decimal as D

import pytest
from django.contrib.auth.base_user import AbstractBaseUser
from django.db import transaction
from django.test import Client
from django.urls import reverse

from avance import reglas, saldo_inicial
from avance.tests.utiles import medir
from obras.models import Obra
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.models import Lote, PartidaDeControl, Presupuesto
from presupuesto.tests.utiles import (
    MALLA_DE_LOSA,
    TRABES,
    cimentacion,
    con_cimentacion_y_losas,
    concepto_de_la_losa,
    publicar_sintetico,
    renglon_de_opus,
)
from tests import hilos
from tests.elementos import elemento, etiqueta, mensajes, texto
from tests.envio import lo_que_manda

pytestmark = pytest.mark.django_db

FORMULARIO = "[data-saldo-del-lote]"
UNA_CAMBIO = "1 partida cambió mientras capturabas: no se guardó. Vuelve a revisarla."
DOS_CAMBIARON = "2 partidas cambiaron mientras capturabas: no se guardaron. Vuelve a revisarlas."
NOMBRES = ("Cimentación", "Muros", "Aplanado")


def _de_opus(edificio: int) -> dict[str, int]:
    return {
        "Cimentación": cimentacion(edificio),
        "Muros": concepto_de_la_losa(edificio, 1, TRABES),
        "Aplanado": concepto_de_la_losa(edificio, 2, MALLA_DE_LOSA),
    }


@dataclass
class Escenario:
    obra: Obra
    presupuesto: Presupuesto
    gente: dict[str, AbstractBaseUser]
    partidas: dict[tuple[str, int], PartidaDeControl]
    edificios: int
    muros_mide: str = ""  # la medida de Muros del Edificio 2, en M2; vacía: sin medida

    def lote(self, edificio: int) -> Lote | None:
        return self.partidas["Muros", edificio].lote

    def guarda(self, edificio: int, **valores) -> None:
        """Lo que ya estaba guardado antes de que nadie abriera la pantalla."""
        saldo_inicial.guardar(
            self.presupuesto,
            self.lote(edificio),
            {self.partidas[nombre, edificio]: valor for nombre, valor in valores.items()},
        )

    def mide(self, total: str = "") -> None:
        """Muros y Aplanado son conceptos: sin unidad no tienen medida del avance."""
        self.muros_mide = total
        for edificio in range(1, self.edificios + 1):
            ids = _de_opus(edificio)
            medir(self.presupuesto, ids["Aplanado"], "10", "")
            suya = total and (edificio == 2 or self.edificios == 1)
            medir(self.presupuesto, ids["Muros"], *((total, "M2") if suya else ("10", "")))

    def dice(self, edificio: int = 2) -> dict[str, int | str | None]:
        """Lo guardado de cada partida: su % o «30 de 40 M2 · 75 %»; None si nunca se guardó."""
        nombres = {p.pk: nombre for (nombre, en), p in self.partidas.items() if en == edificio}
        leido = {}
        for fila in saldo_inicial.filas(self.presupuesto, self.lote(edificio)):
            g = fila.guardado
            leido[nombres[fila.partida.pk]] = (
                f"{g.medida_cantidad.normalize():f} de {g.medida_total.normalize():f} "
                f"{g.medida_unidad} · {g.paso} %"
                if fila.en_cantidad
                else g and g.paso
            )
        return leido

    def url(self, edificio: int = 2) -> str:
        lote = self.lote(edificio)
        if lote is None:
            return reverse("avance:saldo_del_presupuesto", args=[self.presupuesto.pk])
        return reverse("avance:saldo_del_lote", args=[self.presupuesto.pk, lote.pk])

    def abre(self, quien: str, edificio: int = 2) -> "Pantalla":
        cliente = Client()
        cliente.force_login(self.gente[quien])
        return Pantalla(self, cliente, edificio, cliente.get(self.url(edificio)).text)


@dataclass
class Pantalla:
    """El saldo de un lote como lo tiene abierto una persona."""

    e: Escenario
    cliente: Client
    edificio: int
    html: str
    url: str = ""  # a dónde llegó, si redirigió

    def envio(self, cambios: dict[str, int | str], **boton) -> dict:
        """El formulario tal como se pintó, con lo que la persona cambió: `{partida: 75}` elige ese
        % y `{partida: "20"}` escribe la cantidad."""
        datos = dict(lo_que_manda(self.html, FORMULARIO))
        for nombre, valor in cambios.items():
            pk = self.e.partidas[nombre, self.edificio].pk
            if isinstance(valor, str):
                assert f"cantidad-{pk}" in datos
                datos[f"cantidad-{pk}"] = valor
            elif valor in reglas.ATAJOS:
                datos[f"paso-{pk}"] = str(valor)
            else:
                datos |= {f"paso-{pk}": reglas.OTRA, f"otro-{pk}": str(valor)}
        for nombre in boton:
            assert f'name="{nombre}"' in elemento(self.html, FORMULARIO)
        return datos | (boton or {"guardar": "1"})

    def manda(self, cambios: dict[str, int | str] | None = None, **boton) -> "Pantalla":
        """La envía y devuelve la pantalla que le contesta."""
        return self.manda_tal_cual(self.envio(cambios or {}, **boton))

    def manda_tal_cual(self, datos: dict) -> "Pantalla":
        respuesta = self.cliente.post(self.e.url(self.edificio), datos, follow=True)
        assert respuesta.status_code == 200
        llego = respuesta.redirect_chain[-1][0] if respuesta.redirect_chain else ""
        return Pantalla(self.e, self.cliente, self.edificio, respuesta.text, llego)

    def copia(self, cambios: dict[str, int | str] | None = None) -> "Pantalla":
        return self.manda(cambios, copiar="1")

    def al_100_hasta(self, nombre: str) -> "Pantalla":
        return self.manda(hasta=str(self.e.partidas[nombre, self.edificio].pk))

    def mensajes(self) -> list[str]:
        return mensajes(self.html)

    def _renglon(self, nombre: str) -> str:
        return elemento(self.html, f"#partida-{self.e.partidas[nombre, self.edificio].pk}")

    def avisos(self) -> dict[str, str]:
        """El aviso de cada renglón que lo trae."""
        return {
            nombre: texto(elemento(renglon, "[data-cambio]"))
            for nombre in NOMBRES
            if "data-cambio" in (renglon := self._renglon(nombre))
        }

    def descripciones(self, nombre: str) -> list[str | None]:
        """El `id` de lo que describe a cada control de la partida (los campos de texto y el grupo
        de los atajos), en su orden; None en el que no lleva."""
        controles = re.findall(
            r'<input type="text"[^>]*>|<div[^>]*role="radiogroup"[^>]*>', self._renglon(nombre)
        )
        leidos = (re.search(r'aria-describedby="([^"]+)"', control) for control in controles)
        return [leido and leido[1] for leido in leidos]

    def se_lee(self, nombre: str) -> str:
        return texto(elemento(self._renglon(nombre), "[data-paso]"))

    def casilla(self, nombre: str) -> tuple[str, str, str]:
        """Lo que trae el control: el % elegido, lo escrito en «Otra» y la cantidad."""
        pk = self.e.partidas[nombre, self.edificio].pk
        datos = dict(lo_que_manda(self.html, FORMULARIO))
        return tuple(datos.get(f"{campo}-{pk}", "") for campo in ("paso", "otro", "cantidad"))


def _escenario(edificios: int, nivel_de_lotificacion: int | None) -> Escenario:
    obra = crear_obra()
    gente = {nombre: crear_usuario(nombre) for nombre in ("ana", "beto")}
    for usuario in gente.values():
        asignar(usuario, "control-de-obra", obra)
    presupuesto = publicar_sintetico(
        obra,
        con_cimentacion_y_losas(edificios),
        nivel_de_lotificacion=nivel_de_lotificacion,
    ).presupuesto
    nombres = {renglon_de_opus(presupuesto, i): nombre for nombre, i in _de_opus(1).items()}
    partidas.elegir(gente["ana"], presupuesto, list(nombres), nombres=nombres)
    por_su_renglon = {p.renglon.opus_id: p for p in vigente.partidas(presupuesto)}
    e = Escenario(
        obra,
        presupuesto,
        gente,
        {
            (nombre, edificio): por_su_renglon[opus_id]
            for edificio in range(1, edificios + 1)
            for nombre, opus_id in _de_opus(edificio).items()
        },
        edificios,
    )
    e.mide()
    saldo_inicial.abrir(gente["ana"], obra)
    return e


@pytest.fixture
def e():
    e = _escenario(3, 2)
    e.guarda(1, Cimentación=50, Muros=25, Aplanado=0)
    e.guarda(2, Cimentación=0, Muros=0, Aplanado=0)
    return e


@pytest.fixture
def dos(e):
    """Ana y Beto, con el Edificio 2 abierto antes de que cualquiera guarde."""
    return e.abre("ana"), e.abre("beto")


def ahora(paso: int) -> str:
    return f"Cambió mientras capturabas: ahora dice {paso} %. Vuelve a revisarla."


# Se rechaza solo la partida que otro cambió, y lo no tocado se queda como está


def test_se_rechaza_solo_la_que_otro_cambio_y_reenviada_gana_lo_suyo(e, dos):
    ana, beto = dos
    ana.manda({"Muros": 75})

    vuelve = beto.manda({"Muros": 40, "Cimentación": 50})

    assert e.dice() == {"Cimentación": 50, "Muros": 75, "Aplanado": 0}
    assert vuelve.url == ""
    assert vuelve.mensajes() == [UNA_CAMBIO, f"Guardado: {e.lote(2).nombre}."]
    assert vuelve.avisos() == {"Muros": ahora(75)}
    assert vuelve.se_lee("Muros") == "75 %"
    assert vuelve.casilla("Muros") == (reglas.OTRA, "40", "")

    otra_vez = vuelve.manda()

    assert e.dice() == {"Cimentación": 50, "Muros": 40, "Aplanado": 0}
    assert otra_vez.avisos() == {} and otra_vez.url


def test_dos_en_conflicto_se_cuentan_y_la_tercera_se_guarda(e, dos):
    ana, beto = dos
    ana.manda({"Cimentación": 25, "Muros": 75})

    vuelve = beto.manda({"Cimentación": 50, "Muros": 40, "Aplanado": 25})

    assert e.dice() == {"Cimentación": 25, "Muros": 75, "Aplanado": 25}
    assert vuelve.mensajes()[0] == DOS_CAMBIARON
    assert vuelve.avisos() == {"Cimentación": ahora(25), "Muros": ahora(75)}


def test_lo_que_no_toco_se_queda_como_esta_sin_aviso(e, dos):
    ana, beto = dos
    ana.manda({"Muros": 75})

    vuelve = beto.manda({"Cimentación": 50})

    assert e.dice() == {"Cimentación": 50, "Muros": 75, "Aplanado": 0}
    assert vuelve.mensajes() == [f"Guardado: {e.lote(2).nombre}."]
    assert vuelve.avisos() == {}


def test_si_solo_hubo_conflicto_no_dice_guardado(e, dos):
    ana, beto = dos
    ana.manda({"Muros": 75})

    vuelve = beto.manda({"Muros": 40})

    assert e.dice()["Muros"] == 75
    assert vuelve.mensajes() == [UNA_CAMBIO]


def test_lo_no_tocado_sigue_sin_tocar_despues_de_un_conflicto_en_otra(e, dos):
    ana, beto = dos
    ana = ana.manda({"Muros": 75, "Aplanado": 25})

    vuelve = beto.manda({"Muros": 40})
    ana.manda({"Aplanado": 100})
    vuelve.manda()

    assert e.dice() == {"Cimentación": 0, "Muros": 40, "Aplanado": 100}


def test_la_que_no_toco_vuelve_como_se_le_mostro_y_si_luego_la_escribe_se_lo_dice(e, dos):
    """Aplanado, que Ana cambió y Beto no tocó, vuelve con lo que mostraba al abrir y sin aviso. Si
    Beto lo cambia después, choca: hasta entonces nadie le dijo que Ana lo había cambiado."""
    ana, beto = dos
    ana.manda({"Muros": 75, "Aplanado": 25})

    vuelve = beto.manda({"Muros": 40})

    assert vuelve.avisos() == {"Muros": ahora(75)}
    assert vuelve.casilla("Aplanado") == ("0", "", "")

    otra_vez = vuelve.manda({"Aplanado": 50})

    assert e.dice() == {"Cimentación": 0, "Muros": 40, "Aplanado": 25}
    assert otra_vez.avisos() == {"Aplanado": ahora(25)}


def test_en_un_presupuesto_sin_lotes_es_igual():
    e = _escenario(1, None)
    e.guarda(1, Cimentación=0, Muros=0, Aplanado=0)
    ana, beto = e.abre("ana", 1), e.abre("beto", 1)
    ana.manda({"Muros": 75})

    vuelve = beto.manda({"Muros": 40, "Cimentación": 50})

    assert e.dice(1) == {"Cimentación": 50, "Muros": 75, "Aplanado": 0}
    assert vuelve.mensajes() == [UNA_CAMBIO, f"Guardado: {e.presupuesto.nombre}."]
    assert vuelve.avisos() == {"Muros": ahora(75)}


# Las partidas con medida se comparan en % y en cantidad, aunque su campo llegue vacío


@pytest.fixture
def con_medida(e):
    """Muros del Edificio 2, contra 40 M2, guardado en 18 (45 %)."""
    e.mide("40")
    e.guarda(2, Muros=reglas.Cantidad(D("18")))
    return e


def test_con_medida_se_rechaza_la_cantidad_y_se_lee_la_que_puso_otro(con_medida):
    e = con_medida
    ana, beto = e.abre("ana"), e.abre("beto")
    assert beto.casilla("Muros") == ("", "", "")
    ana.manda({"Muros": "30"})

    vuelve = beto.manda({"Muros": "20", "Cimentación": 50})

    assert e.dice() == {"Cimentación": 50, "Muros": "30 de 40 M2 · 75 %", "Aplanado": 0}
    assert vuelve.avisos() == {"Muros": ahora(75)}
    assert vuelve.casilla("Muros") == ("", "", "20")
    # Reenviada, gana lo suyo.
    vuelve.manda()
    assert e.dice()["Muros"] == "20 de 40 M2 · 50 %"


def test_el_aviso_se_oye_en_cada_campo_de_la_partida_que_cambio(con_medida):
    """Quien va de campo en campo con un lector de pantalla no pasa por el aviso: cada control de la
    partida lo lleva como descripción (la cantidad, los atajos y «Otra»)."""
    e = con_medida
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda({"Muros": "30", "Aplanado": 25})

    vuelve = beto.manda({"Muros": "20", "Aplanado": 75, "Cimentación": 50})

    assert vuelve.avisos().keys() == {"Muros", "Aplanado"}
    muros, aplanado = (f"cambio-{e.partidas[nombre, 2].pk}" for nombre in ("Muros", "Aplanado"))
    assert vuelve.descripciones("Muros") == [muros] * 3
    assert vuelve.descripciones("Aplanado") == [aplanado] * 2  # sin medida, no pide cantidad
    assert vuelve.descripciones("Cimentación") == [None] * 2
    assert "data-cambio" in etiqueta(vuelve.html, f"#{muros}")
    assert "data-cambio" in etiqueta(vuelve.html, f"#{aplanado}")


def test_una_cantidad_que_da_el_mismo_porcentaje_tambien_es_un_cambio(con_medida):
    e = con_medida
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda({"Muros": "18.1"})

    vuelve = beto.manda({"Muros": "20"})

    assert e.dice()["Muros"] == "18.1 de 40 M2 · 45 %"
    assert vuelve.avisos() == {"Muros": ahora(45)}
    assert vuelve.se_lee("Muros") == "18.1 de 40 M2 · 45 %"


def test_lo_mostrado_se_lee_con_todos_los_decimales_que_se_guardan(e):
    """Hasta seis. Leído a medias, sería como si no hubiera llegado y pisaría lo de Ana."""
    e.mide("40")
    e.guarda(2, Muros=reglas.Cantidad(D("18.123456")))
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda({"Muros": "18.125"})

    vuelve = beto.manda({"Muros": "20"})

    assert e.dice()["Muros"] == "18.125 de 40 M2 · 45 %"
    assert vuelve.avisos() == {"Muros": ahora(45)}


def test_el_mismo_porcentaje_sin_cantidad_no_es_lo_mismo_que_con_ella(e):
    e.mide("40")
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda({"Muros": 75})

    vuelve = beto.manda({"Muros": "30"})

    assert e.dice()["Muros"] == 75
    assert vuelve.avisos() == {"Muros": ahora(75)}


def test_con_medida_lo_no_tocado_se_queda_como_lo_dejo_otro(con_medida):
    e = con_medida
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda({"Muros": "30"})

    vuelve = beto.manda({"Cimentación": 50})

    assert e.dice() == {"Cimentación": 50, "Muros": "30 de 40 M2 · 75 %", "Aplanado": 0}
    assert vuelve.avisos() == {} and UNA_CAMBIO not in vuelve.mensajes()


def test_una_version_nueva_no_es_un_cambio_de_otra_persona(con_medida):
    e = con_medida
    beto = e.abre("beto")
    publicar_sintetico(e.obra, con_cimentacion_y_losas(e.edificios))
    e.mide("36")

    vuelve = beto.manda({"Muros": "20"})

    assert e.dice()["Muros"] == "20 de 36 M2 · 55 %"
    assert vuelve.avisos() == {} and UNA_CAMBIO not in vuelve.mensajes()


def test_escribir_la_misma_cantidad_la_pasa_al_total_de_hoy(e):
    """45 de 40 M2 quedó «más de lo presupuestado»; con un total nuevo de 45, ya no lo es."""
    e.mide("40")
    e.guarda(2, Muros=reglas.Cantidad(D("45")))
    e.mide("45")
    beto = e.abre("beto")
    beto.manda()
    assert e.dice()["Muros"] == "45 de 40 M2 · 100 %"  # control: sin tocar no se mueve

    beto.manda({"Muros": "45"})

    assert e.dice()["Muros"] == "45 de 45 M2 · 100 %"


# Si los dos mandan lo mismo, no hay aviso


def test_los_dos_ponen_el_mismo_porcentaje(e, dos):
    ana, beto = dos
    ana.manda({"Muros": 75})

    vuelve = beto.manda({"Muros": 75, "Cimentación": 50})

    assert e.dice() == {"Cimentación": 50, "Muros": 75, "Aplanado": 0}
    assert vuelve.mensajes() == [f"Guardado: {e.lote(2).nombre}."]


def test_los_dos_escriben_la_misma_cantidad(con_medida):
    e = con_medida
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda({"Muros": "30"})

    vuelve = beto.manda({"Muros": "30"})

    assert e.dice()["Muros"] == "30 de 40 M2 · 75 %"
    assert vuelve.mensajes() == [f"Guardado: {e.lote(2).nombre}."]


def test_la_que_los_dos_pusieron_igual_ya_no_es_de_beto_si_ana_la_vuelve_a_cambiar(e, dos):
    """Con un conflicto en otra partida, la que ya decía lo mismo vuelve con lo de ahora como lo
    mostrado: al reenviar no choca ni regresa lo de Ana."""
    ana, beto = dos
    ana = ana.manda({"Muros": 75, "Aplanado": 25})
    vuelve = beto.manda({"Muros": 40, "Aplanado": 25})
    assert vuelve.avisos() == {"Muros": ahora(75)}
    ana.manda({"Aplanado": 50})

    otra_vez = vuelve.manda()

    assert e.dice() == {"Cimentación": 0, "Muros": 40, "Aplanado": 50}
    assert otra_vez.avisos() == {}


# Los atajos se saltan la partida que otro cambió, y dicen lo que dice ahora


def test_copiar_se_salta_la_que_otro_cambio_y_llena_las_demas(e, dos):
    ana, beto = dos
    ana.manda({"Muros": 75})

    vuelve = beto.copia()

    assert e.dice() == {"Cimentación": 50, "Muros": 75, "Aplanado": 0}
    assert vuelve.mensajes()[0] == UNA_CAMBIO
    assert vuelve.avisos() == {"Muros": ahora(75)}
    assert vuelve.casilla("Muros") == ("75", "", "")

    vuelve.manda()

    assert e.dice() == {"Cimentación": 50, "Muros": 75, "Aplanado": 0}


def test_copiar_lo_mismo_que_mostraba_tambien_dice_la_que_otro_cambio(e, dos):
    ana, beto = dos
    ana.manda({"Aplanado": 75})

    vuelve = beto.copia()

    assert e.dice() == {"Cimentación": 50, "Muros": 25, "Aplanado": 75}
    assert vuelve.avisos() == {"Aplanado": ahora(75)}


def test_copiar_conserva_lo_que_la_persona_si_escribio_en_la_rechazada(e, dos):
    ana, beto = dos
    ana.manda({"Muros": 75})

    vuelve = beto.copia({"Muros": 40})

    assert e.dice()["Muros"] == 75
    assert vuelve.casilla("Muros") == (reglas.OTRA, "40", "")
    assert vuelve.casilla("Cimentación") == ("50", "", "")


def test_todo_al_100_se_salta_la_que_otro_bajo(e):
    e.guarda(2, Cimentación=100)
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda({"Cimentación": 75})

    vuelve = beto.al_100_hasta("Muros")

    assert e.dice() == {"Cimentación": 75, "Muros": 100, "Aplanado": 0}
    assert vuelve.avisos() == {"Cimentación": ahora(75)}


def test_todo_al_100_no_avisa_de_la_que_otro_ya_puso_al_100(e, dos):
    ana, beto = dos
    ana.manda({"Cimentación": 100})

    vuelve = beto.al_100_hasta("Muros")

    assert e.dice() == {"Cimentación": 100, "Muros": 100, "Aplanado": 0}
    assert vuelve.mensajes() == [f"Guardado: {e.lote(2).nombre}."]


def test_todo_al_100_no_avisa_de_la_que_va_despues(e, dos):
    ana, beto = dos
    ana.manda({"Aplanado": 75})

    vuelve = beto.al_100_hasta("Muros")

    assert e.dice() == {"Cimentación": 100, "Muros": 100, "Aplanado": 75}
    assert vuelve.mensajes() == [f"Guardado: {e.lote(2).nombre}."]


def test_todo_al_100_con_medida_se_salta_la_que_otro_cambio(con_medida):
    e = con_medida
    ana, beto = e.abre("ana"), e.abre("beto")
    ana.manda({"Muros": "30"})

    vuelve = beto.al_100_hasta("Muros")

    assert e.dice() == {"Cimentación": 100, "Muros": "30 de 40 M2 · 75 %", "Aplanado": 0}
    assert vuelve.avisos() == {"Muros": ahora(75)}
    assert vuelve.casilla("Muros") == ("", "", "")


def test_copiar_sin_que_nadie_cambie_nada_no_avisa(e, dos):
    _, beto = dos

    vuelve = beto.copia()

    assert e.dice() == {"Cimentación": 50, "Muros": 25, "Aplanado": 0}
    assert vuelve.mensajes() == [f"Guardado: {e.lote(2).nombre}."]


# «Guardar y seguir con…» se queda en la pantalla si hubo un conflicto


def test_guardar_y_seguir_se_queda_si_hubo_un_conflicto(e, dos):
    ana, beto = dos
    ana.manda({"Muros": 75})

    vuelve = beto.manda({"Muros": 40, "Cimentación": 50}, siguiente="1")

    assert vuelve.url == ""
    assert vuelve.mensajes()[0] == UNA_CAMBIO
    assert vuelve.avisos() == {"Muros": ahora(75)}
    assert e.dice() == {"Cimentación": 50, "Muros": 75, "Aplanado": 0}


def test_guardar_y_seguir_pasa_al_otro_lote_si_no_lo_hubo(e, dos):
    ana, beto = dos
    ana.manda({"Muros": 75})

    vuelve = beto.manda({"Cimentación": 50}, siguiente="1")

    assert vuelve.url == e.url(3)
    assert vuelve.mensajes() == [f"Guardado: {e.lote(2).nombre}."]
    assert e.dice() == {"Cimentación": 50, "Muros": 75, "Aplanado": 0}


# Tras un valor que no se lee, lo no tocado sigue contando como no tocado


def test_tras_un_valor_que_no_se_lee_lo_no_tocado_sigue_sin_tocar(e, dos):
    ana, beto = dos
    ana.manda({"Muros": 75})

    vuelve = beto.manda({"Aplanado": 150})

    assert e.dice() == {"Cimentación": 0, "Muros": 75, "Aplanado": 0}
    assert texto(elemento(vuelve.html, "[data-rechazo]")) == reglas.POR_PORCENTAJE

    corregida = vuelve.manda({"Aplanado": 50})

    assert e.dice() == {"Cimentación": 0, "Muros": 75, "Aplanado": 50}
    assert corregida.mensajes() == [f"Guardado: {e.lote(2).nombre}."]


# Lo que nunca se guardó y lo que llega sin lo mostrado se guardan como hoy


def _falta(e, edificio: int) -> bool:
    ubicaciones = saldo_inicial.panorama(e.obra).ubicaciones
    return next(u.falta for u in ubicaciones if u.lote == e.lote(edificio))


def test_guardar_sin_tocar_nada_un_lote_que_falta_lo_deja_en_0(e):
    assert e.dice(3) == {"Cimentación": None, "Muros": None, "Aplanado": None}
    assert _falta(e, 3)

    e.abre("beto", 3).manda()

    assert e.dice(3) == {"Cimentación": 0, "Muros": 0, "Aplanado": 0}
    assert not _falta(e, 3)


def test_en_un_lote_que_falta_se_queda_la_que_otro_guardo_mientras_tanto(e):
    beto = e.abre("beto", 3)
    e.guarda(3, Muros=75)

    vuelve = beto.manda()

    assert e.dice(3) == {"Cimentación": 0, "Muros": 75, "Aplanado": 0}
    assert vuelve.avisos() == {} and not _falta(e, 3)


def test_en_un_lote_que_falta_el_conflicto_en_una_deja_las_demas_en_0_y_lo_dice(e):
    beto = e.abre("beto", 3)
    e.guarda(3, Muros=75)

    vuelve = beto.manda({"Muros": 40})

    assert e.dice(3) == {"Cimentación": 0, "Muros": 75, "Aplanado": 0}
    assert vuelve.mensajes() == [UNA_CAMBIO, f"Guardado: {e.lote(3).nombre}."]
    assert vuelve.avisos() == {"Muros": ahora(75)}
    assert not _falta(e, 3)


@pytest.mark.parametrize(
    "tenia",
    [None, "", "0", "x:", "0:x", "0:1:2", "-1:", "101:", "²:", "0:NaN", "0:" + "9" * 5000],
    ids=lambda tenia: "no-llego" if tenia is None else tenia[:8] or "vacio",
)
def test_lo_que_llega_sin_lo_mostrado_se_guarda_como_llega(e, dos, tenia):
    ana, beto = dos
    ana.manda({"Muros": 75})
    datos = beto.envio({"Muros": 40})
    campo = f"tenia-{e.partidas['Muros', 2].pk}"
    assert datos.pop(campo) == "0:"
    if tenia is not None:
        datos[campo] = tenia

    vuelve = beto.manda_tal_cual(datos)

    assert e.dice()["Muros"] == 40
    assert vuelve.avisos() == {}


# Dos envíos a la vez no se cuelan


def _a_la_vez(e, una: Pantalla, otra: Pantalla, de_una: dict, de_otra: dict) -> list[Pantalla]:
    """Los dos envíos leen el lote y llegan a esperar el candado de la obra, `una` primero."""
    with transaction.atomic():
        Obra.objects.select_for_update().get(pk=e.obra.pk)
        primera = hilos.en_otro_hilo(lambda: una.manda(de_una))
        hilos.esperan_un_candado(1)
        segunda = hilos.en_otro_hilo(lambda: otra.manda(de_otra))
        hilos.esperan_un_candado(2)
    return [primera.resultado(), segunda.resultado()]


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_a_la_vez_en_la_misma_partida_queda_la_primera_y_la_otra_se_rechaza(e, dos):
    ana, beto = dos

    _, vuelve = _a_la_vez(e, ana, beto, {"Muros": 75}, {"Muros": 40})

    assert e.dice() == {"Cimentación": 0, "Muros": 75, "Aplanado": 0}
    assert vuelve.mensajes() == [UNA_CAMBIO]
    assert vuelve.avisos() == {"Muros": ahora(75)}


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_a_la_vez_en_partidas_distintas_quedan_las_dos(e, dos):
    ana, beto = dos

    vuelven = _a_la_vez(e, ana, beto, {"Muros": 75}, {"Cimentación": 50})

    assert e.dice() == {"Cimentación": 50, "Muros": 75, "Aplanado": 0}
    assert [vuelve.avisos() for vuelve in vuelven] == [{}, {}]
