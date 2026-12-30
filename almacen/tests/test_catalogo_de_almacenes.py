"""El catálogo de almacenes, en Administración (spec #210, ticket #212): Inés, que administra obras,
ve qué obras surte cada almacén, le cambia el nombre, le conecta una obra y separa la que conectó
por error. Cumbres Etapa 1, Cumbres Etapa 2 y Los Fresnos nacen cada una con su almacén; Tomás es
almacenista de las tres. Lo que necesita un pedido está en
`compras/tests/test_conectar_una_obra_con_compras.py`."""

from decimal import Decimal as D

import pytest
from django.test import Client
from django.urls import reverse

from almacen import ajustes, almacenes, conexiones, conteos, libro, traspasos
from almacen.models import Almacen, MotivoDeAjuste
from almacen.tests.inventario_inicial import direccion_de
from almacen.tests.test_libro import _insumo
from almacen.unidades import Cantidad
from cuentas.models import Cambio
from obras import parametros
from obras.models import Obra
from obras.tests.utiles import asignar, crear_administrador, crear_obra, crear_usuario
from presupuesto.models import Insumo, TipoRecurso
from tests.almacen_compartido import comparten
from tests.elementos import (
    elemento,
    elementos,
    mensajes,
    mensajes_con_su_nivel,
    opciones,
    texto,
)

pytestmark = pytest.mark.django_db

ETAPA_1, ETAPA_2, FRESNOS = "Cumbres Etapa 1", "Cumbres Etapa 2", "Los Fresnos"
YA_TIENE = f"{ETAPA_2} ya tiene movimientos de almacén: no puede cambiar de almacén."


class Mundo:
    def __init__(self):
        self.ines, self.tomas = crear_administrador("ines"), crear_usuario("tomas")
        self.uno, self.dos, self.fresnos = (crear_obra(n) for n in (ETAPA_1, ETAPA_2, FRESNOS))
        for obra in (self.uno, self.dos, self.fresnos):
            asignar(self.tomas, "almacenista", obra)
        self.cliente = Client()
        self.cliente.force_login(self.ines)

    def entra(self, insumo, cantidad, costo="200"):
        libro.registrar_entrada(
            insumo,
            Cantidad(D(cantidad)),
            costo_unitario=D(costo),
            origen=insumo.obra,
            quien=self.tomas,
        )

    def catalogo(self) -> dict[str, list[str]]:
        """Cada almacén de la pantalla y las obras a las que dice que surte."""
        pagina = self.cliente.get(reverse("almacen:almacenes")).text
        return {
            texto(elemento(fila, "[data-nombre]")): [
                texto(obra) for obra in elementos(fila, "[data-surte-a]")
            ]
            for fila in elementos(pagina, "[data-almacen]")
        }

    def pantalla(self, obra) -> str:
        return self.cliente.get(_url("almacen", obra)).text

    def conecta(self, obra, *, con, **mas):
        """Inés conecta `obra` al almacén de la obra `con`."""
        return self.cliente.post(_url("conectar_obra", con), {"obra": obra.pk, **mas}, follow=True)

    def separa(self, obra):
        url = reverse("almacen:separar_obra", args=[almacenes.de(obra).pk, obra.pk])
        return self.cliente.post(url, follow=True)

    def renombra(self, obra, nombre):
        return self.cliente.post(_url("almacen", obra), {"nombre": nombre}, follow=True)


def _url(ruta, obra) -> str:
    return reverse(f"almacen:{ruta}", args=[almacenes.de(obra).pk])


def _rechazo(respuesta) -> list[str]:
    """Lo que dice el formulario de conectar cuando no conecta."""
    conectar = elemento(respuesta.text, "[data-conectar]")
    lista = conectar.partition('<ul class="errorlist')[2].partition("</ul>")[0]
    return [texto(f"<li{uno}") for uno in lista.split("<li")[1:]]


@pytest.fixture
def m():
    return Mundo()


@pytest.fixture
def con_100(m):
    """Etapa 1 tiene 100 bulto de cemento; Etapa 2 tiene la clave y ningún movimiento."""
    m.cemento = _insumo(m.uno, "MAT-CEM", "bulto", "Cemento gris")
    m.cemento_2 = _insumo(m.dos, "MAT-CEM", "bulto", "Cemento gris")
    m.entra(m.cemento, "100")
    return m


CADA_UNA = {ETAPA_1: [ETAPA_1], ETAPA_2: [ETAPA_2], FRESNOS: [FRESNOS]}
JUNTAS = {ETAPA_1: [ETAPA_1, ETAPA_2], FRESNOS: [FRESNOS]}


# --- Quién entra ------------------------------------------------------------------------------


def test_ines_ve_los_tres_almacenes_y_tomas_no_abre_el_catalogo_ni_lo_cambia(m, client):
    comparten(m.dos, con=m.uno)
    client.force_login(m.tomas)
    antes = list(Cambio.objects.values_list("pk", flat=True))

    pedidas = [
        client.get(reverse("almacen:almacenes")),
        client.get(_url("almacen", m.uno)),
        client.post(_url("almacen", m.uno), {"nombre": "Cumbres"}),
        client.post(_url("conectar_obra", m.uno), {"obra": m.fresnos.pk}),
        client.post(reverse("almacen:separar_obra", args=[almacenes.de(m.uno).pk, m.dos.pk])),
    ]

    assert [respuesta.status_code for respuesta in pedidas] == [403] * 5
    assert m.catalogo() == JUNTAS
    assert list(Cambio.objects.values_list("pk", flat=True)) == antes
    # Control: Tomás sí abre lo suyo, y su menú no trae «Almacenes»; el de Inés, sí.
    suya = client.get(reverse("almacen:existencias", args=[m.uno.pk]))
    assert suya.status_code == 200
    liga = f'href="{reverse("almacen:almacenes")}"'
    assert liga not in suya.text
    de_ines = m.cliente.get(reverse("almacen:almacenes")).text
    assert liga in elemento(elemento(de_ines, "#menu"), '[data-modulo="Administración"]')


def test_el_catalogo_enseña_cada_almacen_con_su_obra_tambien_la_que_llego_sin_el(m):
    assert m.catalogo() == CADA_UNA

    Obra.objects.bulk_create(  # sin la señal que le da su almacén
        [Obra(nombre="Torre Arce", fecha_de_corte="2026-10-01", umbral_de_autorizacion=D("1"))]
    )

    assert m.catalogo() == CADA_UNA | {"Torre Arce": ["Torre Arce"]}


# --- El nombre --------------------------------------------------------------------------------


def test_ines_le_cambia_el_nombre_al_almacen(con_100):
    m = con_100
    m.conecta(m.dos, con=m.uno)

    respuesta = m.renombra(m.uno, "  Cumbres ")

    assert mensajes(respuesta.text) == ["Almacén Cumbres guardado."]
    assert m.catalogo() == {"Cumbres": [ETAPA_1, ETAPA_2], FRESNOS: [FRESNOS]}


def test_los_espacios_de_mas_no_entran_al_nombre(m):
    m.renombra(m.uno, " Bodega   Norte ")
    assert almacenes.de(m.uno).nombre == "Bodega Norte"

    respuesta = m.renombra(m.dos, "Bodega  Norte")  # y no lo hacen otro nombre

    del_nombre = elemento(respuesta.text, "[data-nombre-del-almacen]")
    assert "El almacén «Bodega Norte» ya existe." in texto(del_nombre)
    assert almacenes.de(m.dos).nombre == ETAPA_2


@pytest.mark.parametrize("nombre", ["Los Fresnos", "los fresnos"])
def test_el_nombre_de_otro_almacen_se_rechaza(m, nombre):
    respuesta = m.renombra(m.uno, nombre)

    del_nombre = elemento(respuesta.text, "[data-nombre-del-almacen]")
    assert f"El almacén «{nombre}» ya existe." in texto(del_nombre)
    assert m.catalogo() == CADA_UNA
    # Control: el suyo con otras mayúsculas sí se guarda.
    m.renombra(m.uno, "CUMBRES ETAPA 1")
    assert "CUMBRES ETAPA 1" in m.catalogo()


def test_un_nombre_que_otro_cambio_mientras_tanto_no_se_pisa(m):
    abierta = _url("almacen", m.uno)
    m.renombra(m.uno, "Bodega Norte")

    respuesta = m.cliente.post(abierta, {"nombre": "Cumbres", "initial-nombre": ETAPA_1})

    assert "ahora dice «Bodega Norte»" in texto(
        elemento(respuesta.text, "[data-nombre-del-almacen]")
    )
    assert "Bodega Norte" in m.catalogo()


# --- Conectar ---------------------------------------------------------------------------------


def test_conectar_una_obra_sin_movimientos_la_pasa_al_otro_almacen(con_100):
    m = con_100
    de_etapa_2 = almacenes.de(m.dos)

    respuesta = m.conecta(m.dos, con=m.uno)

    assert mensajes(respuesta.text) == [f"El almacén {ETAPA_1} ya surte a {ETAPA_2}."]
    assert m.catalogo() == JUNTAS
    assert not Almacen.objects.filter(pk=de_etapa_2.pk).exists()
    assert libro.existencia(m.cemento) == libro.existencia(m.cemento_2) == 100


def test_la_que_conto_y_descarto_su_conteo_no_tiene_historia_y_se_conecta(con_100):
    """Su almacén se queda con la clave que contó, sin movimientos: desaparece igual."""
    m = con_100
    de_etapa_2 = almacenes.de(m.dos)
    conteo = conteos.crear(m.tomas, m.dos)
    conteos.contar(m.tomas, conteos.agregar(m.tomas, conteo, m.cemento_2), D("5"))
    conteos.descartar(conteo)
    assert [e.clave for e in de_etapa_2.existencias.all()] == ["MAT-CEM"]  # control

    m.conecta(m.dos, con=m.uno)

    assert m.catalogo() == JUNTAS
    assert libro.existencia(m.cemento_2) == 100


def test_al_conectar_se_ofrecen_solo_las_obras_de_otros_almacenes(m):
    comparten(m.dos, con=m.uno)

    def ofrece(obra) -> list[str]:
        conectar = elemento(m.pantalla(obra), "[data-conectar]")
        return [nombre for valor, nombre in opciones(conectar) if valor]

    assert ofrece(m.uno) == ofrece(m.dos) == [FRESNOS]
    assert ofrece(m.fresnos) == [ETAPA_1, ETAPA_2]


def test_conectar_otra_vez_deja_lo_mismo_sin_otro_renglon(con_100):
    m = con_100
    m.conecta(m.dos, con=m.uno)
    cambios = Cambio.objects.count()

    respuesta = m.conecta(m.dos, con=m.uno)

    assert mensajes(respuesta.text) == [f"El almacén {ETAPA_1} ya surte a {ETAPA_2}."]
    assert (m.catalogo(), Cambio.objects.count()) == (JUNTAS, cambios)


def test_una_obra_que_sale_de_un_almacen_compartido_no_se_lo_quita_a_las_demas(con_100):
    m = con_100
    m.conecta(m.dos, con=m.uno)

    m.conecta(m.dos, con=m.fresnos)

    assert m.catalogo() == {ETAPA_1: [ETAPA_1], FRESNOS: [ETAPA_2, FRESNOS]}
    assert libro.existencia(m.cemento) == 100


def test_conectar_sin_elegir_la_obra_no_cambia_nada(m):
    respuesta = m.cliente.post(_url("conectar_obra", m.uno), {})

    assert respuesta.status_code == 200
    assert _rechazo(respuesta)
    assert m.catalogo() == CADA_UNA


# --- La historia ------------------------------------------------------------------------------


def _conteo_de_etapa_2(m, cierra) -> None:
    conteo = conteos.crear(m.tomas, m.dos)
    renglon = conteos.agregar(m.tomas, conteo, m.cemento_2)
    conteos.contar(m.tomas, renglon, D("5"))
    conteos.terminar(m.tomas, conteo)
    cierra(direccion_de(m.dos), conteo)


def _con_un_movimiento(m):
    m.entra(m.cemento_2, "1")


def _con_un_traspaso_en_camino(m):
    de_fresnos = _insumo(m.fresnos, "MAT-CEM", "bulto", "Cemento gris")
    m.entra(de_fresnos, "30")
    traspasos.enviar(m.tomas, m.fresnos, m.dos, [traspasos.PorEnviar(de_fresnos, D("8"))])


def _con_un_ajuste_por_autorizar(m):
    ajustes.solicitar(
        m.tomas, m.cemento_2, D("3"), en_mas=True, motivo=MotivoDeAjuste.values[0], detalle="Sobró"
    )


def _con_un_conteo_rechazado(m):
    _conteo_de_etapa_2(m, lambda quien, conteo: conteos.rechazar(quien, conteo, "Mal contado"))


SIN_MOVIMIENTOS = f"{ETAPA_2} ya tiene traspasos, conteos o ajustes: no puede cambiar de almacén."


@pytest.mark.parametrize(
    "prepara, dice",
    [
        (_con_un_movimiento, YA_TIENE),
        (_con_un_traspaso_en_camino, SIN_MOVIMIENTOS),
        (_con_un_ajuste_por_autorizar, SIN_MOVIMIENTOS),
        (_con_un_conteo_rechazado, SIN_MOVIMIENTOS),
    ],
    ids=["movimiento", "traspaso-en-camino", "ajuste-por-autorizar", "conteo-rechazado"],
)
def test_una_obra_con_historia_no_cambia_de_almacen(con_100, prepara, dice):
    m = con_100
    prepara(m)
    cambios = Cambio.objects.count()

    respuesta = m.conecta(m.dos, con=m.uno)

    assert _rechazo(respuesta) == [dice]
    assert (m.catalogo(), Cambio.objects.count()) == (CADA_UNA, cambios)


def test_dos_obras_con_movimientos_no_se_conectan_en_ningun_sentido(con_100):
    m = con_100
    m.entra(m.cemento_2, "20")

    assert _rechazo(m.conecta(m.dos, con=m.uno)) == [YA_TIENE]
    assert _rechazo(m.conecta(m.uno, con=m.dos)) == [YA_TIENE.replace(ETAPA_2, ETAPA_1)]
    assert m.catalogo() == CADA_UNA


# --- El conteo abierto ------------------------------------------------------------------------


@pytest.fixture
def contada(con_100):
    """«Cumbres», el almacén de Etapa 1, con un conteo en captura: 98 de los 100 bulto."""
    m = con_100
    m.renombra(m.uno, "Cumbres")
    m.conteo = conteos.crear(m.tomas, m.uno, todos=True)
    conteos.contar(m.tomas, m.conteo.renglones.get(), D("98"))
    return m


ABIERTO = (
    "El almacén Cumbres tiene un conteo abierto: ninguna obra entra ni sale de él hasta que se "
    "autorice, se rechace o se descarte."
)


def test_un_conteo_abierto_detiene_la_entrada_hasta_que_se_autoriza(contada):
    m = contada
    assert _rechazo(m.conecta(m.dos, con=m.uno)) == [ABIERTO]  # en captura
    conteos.terminar(m.tomas, m.conteo)
    assert _rechazo(m.conecta(m.dos, con=m.uno)) == [ABIERTO]  # por autorizar
    assert m.catalogo() == {"Cumbres": [ETAPA_1], ETAPA_2: [ETAPA_2], FRESNOS: [FRESNOS]}

    conteos.autorizar(direccion_de(m.uno), m.conteo)
    m.conecta(m.dos, con=m.uno)

    assert m.catalogo() == {"Cumbres": [ETAPA_1, ETAPA_2], FRESNOS: [FRESNOS]}
    assert libro.existencia(m.cemento_2) == 98


def test_un_conteo_abierto_detiene_la_salida_de_una_obra_que_no_lo_abrio(con_100):
    m = con_100
    m.conecta(m.dos, con=m.uno)
    m.renombra(m.uno, "Cumbres")
    conteo = conteos.crear(m.tomas, m.uno)

    separada, conectada = m.separa(m.dos), m.conecta(m.dos, con=m.fresnos)

    assert mensajes_con_su_nivel(separada.text) == [(ABIERTO, "error")]
    assert _rechazo(conectada) == [ABIERTO]
    assert m.catalogo() == {"Cumbres": [ETAPA_1, ETAPA_2], FRESNOS: [FRESNOS]}
    conteos.descartar(conteo)  # control
    m.separa(m.dos)
    assert m.catalogo() == {"Cumbres": [ETAPA_1], ETAPA_2: [ETAPA_2], FRESNOS: [FRESNOS]}


# --- Separar ----------------------------------------------------------------------------------


def test_separar_la_que_se_conecto_por_error_le_devuelve_su_almacen_vacio(con_100):
    m = con_100
    m.conecta(m.dos, con=m.uno)
    m.renombra(m.uno, "Cumbres")

    respuesta = m.separa(m.dos)

    assert mensajes(respuesta.text) == [
        f"{ETAPA_2} ya no usa el almacén Cumbres: ahora la surte {ETAPA_2}."
    ]
    assert m.catalogo() == {"Cumbres": [ETAPA_1], ETAPA_2: [ETAPA_2], FRESNOS: [FRESNOS]}
    assert (libro.existencias(m.uno), libro.existencias(m.dos)) == ({m.cemento.pk: 100}, {})


def test_no_se_separa_la_que_compro_ni_la_que_ya_saco(con_100):
    m = con_100
    m.conecta(m.dos, con=m.uno)
    libro.registrar_salida(m.cemento_2, Cantidad(D("1")), origen=m.dos, quien=m.tomas)
    cambios = Cambio.objects.count()

    respuestas = [m.separa(obra) for obra in (m.uno, m.dos)]

    assert [mensajes(r.text) for r in respuestas] == [
        [YA_TIENE.replace(ETAPA_2, ETAPA_1)],
        [YA_TIENE],
    ]
    assert (m.catalogo(), Cambio.objects.count()) == (JUNTAS, cambios)


def test_separar_se_ofrece_solo_si_comparte_y_a_la_que_no_tiene_historia(con_100):
    m = con_100
    assert not elementos(m.pantalla(m.uno), "[data-separar]")  # surte a una sola
    assert mensajes(m.separa(m.uno).text) == [  # mandado a mano
        f"El almacén {ETAPA_1} surte solo a {ETAPA_1}: no hay qué separar."
    ]

    m.conecta(m.dos, con=m.uno)

    pagina = m.pantalla(m.uno)
    de_una, de_dos = (elemento(pagina, f"[data-obra-del-almacen={o.pk}]") for o in (m.uno, m.dos))
    assert not elementos(de_una, "[data-separar]")
    assert "ya tiene movimientos" in texto(de_una)
    assert elementos(de_dos, "[data-separar]")


def test_separar_desde_una_pantalla_vieja_no_la_saca_de_su_almacen_de_hoy(con_100):
    m = con_100
    m.conecta(m.dos, con=m.uno)
    vieja = reverse("almacen:separar_obra", args=[almacenes.de(m.uno).pk, m.dos.pk])
    m.conecta(m.dos, con=m.fresnos)

    respuesta = m.cliente.post(vieja, follow=True)

    assert mensajes(respuesta.text) == [f"El almacén {ETAPA_1} ya no surte a {ETAPA_2}."]
    assert m.catalogo() == {ETAPA_1: [ETAPA_1], FRESNOS: [ETAPA_2, FRESNOS]}


@pytest.mark.parametrize("etapa_1_primero", [True, False])
def test_no_se_separa_la_obra_por_cuya_ficha_va_a_entrar_un_traspaso(etapa_1_primero):
    nombres = [ETAPA_1, ETAPA_2] if etapa_1_primero else [ETAPA_2, ETAPA_1]
    por_nombre = {nombre: crear_obra(nombre) for nombre in nombres}
    uno, dos, fresnos = por_nombre[ETAPA_1], por_nombre[ETAPA_2], crear_obra(FRESNOS)
    quien = crear_usuario("tomas")
    comparten(dos, con=uno)
    tabique, de_fresnos = _insumo(dos, "MAT-TAB", "pza"), _insumo(fresnos, "MAT-TAB", "pza")
    libro.registrar_entrada(
        de_fresnos, Cantidad(D("50")), costo_unitario=D("4"), origen=fresnos, quien=quien
    )
    assert almacenes.con_historia([uno, dos, fresnos]) == {fresnos.pk}  # control
    enviado = traspasos.enviar(quien, fresnos, uno, [traspasos.PorEnviar(de_fresnos, D("10"))])
    renglon = enviado.renglones.get()
    assert renglon.insumo_destino == tabique  # la de Etapa 2, aunque va a Etapa 1

    with pytest.raises(conexiones.ConexionRechazada, match="traspasos, conteos o ajustes"):
        conexiones.separar(quien, dos)

    traspasos.recibir(quien, enviado, {renglon: D("10")})
    assert libro.existencias(uno)[almacenes.representa(uno, tabique).pk] == 10


# --- Las claves en otra unidad ----------------------------------------------------------------


@pytest.mark.parametrize(
    "claves, dice",
    [
        (["MAT-VAR"], [f"MAT-VAR está en TON en {ETAPA_1} y en KG en {ETAPA_2}."]),
        (
            ["MAT-VAR", "MAT-ALA"],
            [
                f"MAT-ALA está en TON en {ETAPA_1} y en KG en {ETAPA_2}.",
                f"MAT-VAR está en TON en {ETAPA_1} y en KG en {ETAPA_2}.",
            ],
        ),
        # Lo que Opus trae sin clave se guarda «None»: es una clave como las demás.
        (["None"], [f"None está en TON en {ETAPA_1} y en KG en {ETAPA_2}."]),
    ],
    ids=["una", "dos", "sin-clave"],
)
def test_una_clave_en_otra_unidad_de_opus_impide_conectar_y_se_dice_cual(con_100, claves, dice):
    m = con_100
    for clave in claves:
        _insumo(m.uno, clave, "TON", "Varilla")
        _insumo(m.dos, clave, "KG", "Varilla")

    respuesta = m.conecta(m.dos, con=m.uno)

    assert _rechazo(respuesta) == dice
    assert m.catalogo() == CADA_UNA


def test_la_misma_unidad_escrita_distinto_y_lo_que_no_se_almacena_no_impiden_conectar(con_100):
    m = con_100
    for obra, ton, jornada in ((m.uno, "TON", "JOR"), (m.dos, "Ton.", "HR")):
        _insumo(obra, "MAT-VAR", ton, "Varilla")
        albanil = _insumo(obra, "MO-ALB", jornada, f"Oficial albañil por {jornada}")
        Insumo.objects.filter(pk=albanil.pk).update(tipo=TipoRecurso.MANO_DE_OBRA)

    m.conecta(m.dos, con=m.uno)

    assert m.catalogo() == JUNTAS


@pytest.mark.parametrize("etapa", ["uno", "dos"])
def test_la_clave_que_solo_se_almacena_en_una_de_las_dos_no_se_compara(con_100, etapa):
    """En la otra es mano de obra: no se almacena, así que no hay dos existencias que juntar."""
    m = con_100
    _insumo(m.uno, "MIX-COL", "m3", "Colado con bomba")
    _insumo(m.dos, "MIX-COL", "JOR", "Cuadrilla de colado")
    de_la_etapa = Insumo.objects.filter(obra=getattr(m, etapa), clave="MIX-COL")
    de_la_etapa.update(tipo=TipoRecurso.MANO_DE_OBRA)

    m.conecta(m.dos, con=m.uno)

    assert m.catalogo() == JUNTAS


def test_se_compara_con_todas_las_obras_del_almacen(con_100):
    m = con_100
    m.conecta(m.dos, con=m.uno)
    _insumo(m.dos, "MAT-VAR", "TON")  # solo Etapa 2 la tiene
    _insumo(m.fresnos, "MAT-VAR", "KG")

    respuesta = m.conecta(m.fresnos, con=m.uno)

    assert _rechazo(respuesta) == [f"MAT-VAR está en TON en {ETAPA_2} y en KG en {FRESNOS}."]


# --- Las claves con otra descripción ----------------------------------------------------------


@pytest.fixture
def blanco(con_100):
    """MAT-CEM dice «Cemento gris» en Etapa 1 y «Cemento blanco» en Etapa 2."""
    con_100.cemento_2.descripcion = "Cemento blanco"
    con_100.cemento_2.save()
    return con_100


def _por_confirmar(respuesta) -> list[tuple[str, str, str]]:
    """(clave, lo que dice en el almacén, lo que dice en la obra) de cada renglón."""
    seccion = elemento(respuesta.text, "[data-por-confirmar]")
    return [
        tuple(
            texto(elemento(fila, f"[data-{columna}]"))
            for columna in ("clave", "del-almacen", "de-la-obra")
        )
        for fila in elementos(seccion, "[data-otra-descripcion]")
    ]


def _huella(respuesta) -> str:
    formulario = elemento(respuesta.text, "[data-confirmar]")
    return formulario.partition('name="confirmadas" value="')[2].partition('"')[0]


def test_una_clave_con_otra_descripcion_se_enseña_y_no_conecta_hasta_confirmar(blanco):
    m = blanco
    for obra in (m.uno, m.dos):  # la que dice lo mismo no sale
        _insumo(obra, "MAT-ARE", "m3", "Arena")

    pregunta = m.conecta(m.dos, con=m.uno)

    assert _por_confirmar(pregunta) == [("MAT-CEM", "Cemento gris", "Cemento blanco")]
    assert m.catalogo() == CADA_UNA

    m.conecta(m.dos, con=m.uno, confirmadas=_huella(pregunta))

    assert m.catalogo() == JUNTAS


def test_se_enseña_cada_texto_distinto_de_las_obras_del_almacen(blanco):
    """Etapa 1 y Torre Arce dicen lo mismo, con otros espacios: salen una vez."""
    m = blanco
    torre_arce = crear_obra("Torre Arce")
    _insumo(torre_arce, "MAT-CEM", "bulto", "Cemento  gris")
    for obra in (m.dos, torre_arce):
        comparten(obra, con=m.uno)
    _insumo(m.fresnos, "MAT-CEM", "bulto", "Mortero")
    juntas = {ETAPA_1: [ETAPA_1, ETAPA_2, "Torre Arce"], FRESNOS: [FRESNOS]}

    pregunta = m.conecta(m.fresnos, con=m.uno)

    assert _por_confirmar(pregunta) == [
        ("MAT-CEM", "Cemento gris", "Mortero"),
        ("MAT-CEM", "Cemento blanco", "Mortero"),
    ]
    assert m.catalogo() == juntas

    m.conecta(m.fresnos, con=m.uno, confirmadas=_huella(pregunta))

    assert m.catalogo() == {ETAPA_1: [ETAPA_1, ETAPA_2, FRESNOS, "Torre Arce"]}


def test_la_misma_descripcion_con_otros_espacios_no_se_pregunta(con_100):
    m = con_100
    m.cemento_2.descripcion = " Cemento   gris "
    m.cemento_2.save()

    m.conecta(m.dos, con=m.uno)

    assert m.catalogo() == JUNTAS


def test_lo_que_cambio_despues_de_enseñarlo_se_vuelve_a_preguntar(blanco):
    m = blanco
    huella = _huella(m.conecta(m.dos, con=m.uno))
    m.cemento_2.descripcion = "Cal hidratada"
    m.cemento_2.save()

    otra_vez = m.conecta(m.dos, con=m.uno, confirmadas=huella)

    assert _por_confirmar(otra_vez) == [("MAT-CEM", "Cemento gris", "Cal hidratada")]
    assert m.catalogo() == CADA_UNA


def test_confirmar_las_descripciones_no_pasa_por_alto_lo_demas(blanco):
    m = blanco
    huella = _huella(m.conecta(m.dos, con=m.uno))
    m.entra(m.cemento_2, "1")

    assert _rechazo(m.conecta(m.dos, con=m.uno, confirmadas=huella)) == [YA_TIENE]


# --- El historial -----------------------------------------------------------------------------


def test_conectar_renombrar_y_separar_dejan_cada_uno_su_renglon(con_100):
    m = con_100
    antes = Cambio.objects.count()
    pk_de_etapa_1 = almacenes.de(m.uno).pk

    m.conecta(m.dos, con=m.uno)
    m.renombra(m.uno, "Cumbres")
    m.renombra(m.uno, "Cumbres")  # sin cambiar nada
    m.separa(m.dos)
    m.renombra(m.uno, "Bodega")

    nuevos = list(Cambio.objects.order_by("pk"))[antes:]
    assert [(c.quien, c.descripcion) for c in nuevos] == [
        (
            m.ines,
            f"Conectó la obra «{ETAPA_2}» al almacén «{ETAPA_1}»; la surtía «{ETAPA_2}». "
            f"El almacén «{ETAPA_2}» se quedó sin obras y desapareció.",
        ),
        (
            m.ines,
            f"Cambió el almacén «{ETAPA_1}», que surte a {ETAPA_1} y {ETAPA_2}: "
            f"nombre {ETAPA_1} → Cumbres.",
        ),
        (m.ines, f"Separó la obra «{ETAPA_2}» del almacén «Cumbres»; ahora la surte «{ETAPA_2}»."),
        (
            m.ines,
            f"Cambió el almacén «Cumbres», que surte a {ETAPA_1}: nombre Cumbres → Bodega.",
        ),
    ]
    conecto, renombro, separo, solo = (c.detalle for c in nuevos)
    assert (conecto["almacen"], conecto["obra"]) == (pk_de_etapa_1, m.dos.pk)
    assert (renombro["almacen"], renombro["obras"]) == (pk_de_etapa_1, [m.uno.pk, m.dos.pk])
    assert "obra" not in renombro
    assert (separo["almacen"], separo["obra"]) == (almacenes.de(m.dos).pk, m.dos.pk)
    assert (solo["almacen"], solo["obra"]) == (pk_de_etapa_1, m.uno.pk)
    # Y así se leen en su pantalla.
    historial = texto(m.cliente.get(reverse("cuentas:historial")).text)
    assert all(c.descripcion in historial for c in nuevos)


def test_dar_de_alta_una_obra_deja_quien_creo_su_almacen(m):
    m.renombra(m.fresnos, "TORRE NORTE")
    cambios = Cambio.objects.count()
    alta = {"fecha_de_corte": "2026-10-01", "umbral_de_autorizacion": "50000"}

    def da_de_alta(nombre):
        return m.cliente.post(reverse("obras:nueva"), {"nombre": nombre, **alta})

    assert da_de_alta(ETAPA_1).status_code == 200  # ya hay una obra así
    assert Cambio.objects.count() == cambios

    assert da_de_alta("Torre Norte").status_code == 302

    obra = Obra.objects.get(nombre="Torre Norte")
    (creo,) = Cambio.objects.order_by("pk")[cambios:]
    assert (creo.quien, creo.descripcion) == (
        m.ines,
        "Creó el almacén «Torre Norte (2)» al dar de alta la obra «Torre Norte».",
    )
    assert creo.detalle == {"almacen": almacenes.de(obra).pk, "obra": obra.pk}


# --- El almacén sigue el nombre de su obra ----------------------------------------------------


def _se_llama(m, obra, nombre):
    parametros.cambiar(
        m.ines,
        obra,
        nombre=nombre,
        fecha_de_corte=obra.fecha_de_corte,
        umbral_de_autorizacion=obra.umbral_de_autorizacion,
    )


def test_al_cambiarle_el_nombre_a_la_obra_cambia_el_de_su_almacen(m):
    editar = reverse("obras:editar", args=[m.fresnos.pk])
    datos = {"fecha_de_corte": "2026-10-01", "umbral_de_autorizacion": "50000"}

    m.cliente.post(editar, {"nombre": "Los Encinos", **datos})

    assert m.catalogo() == {ETAPA_1: [ETAPA_1], ETAPA_2: [ETAPA_2], "Los Encinos": ["Los Encinos"]}


def test_el_almacen_que_sigue_a_su_obra_deja_su_propio_renglon(m):
    comparten(m.dos, con=m.uno)
    antes = Cambio.objects.count()

    _se_llama(m, m.uno, "Cumbres Poniente")  # el de las dos conserva el suyo
    _se_llama(m, m.fresnos, "Los Encinos")

    nuevos = list(Cambio.objects.order_by("pk"))[antes:]
    assert [(c.quien, c.descripcion) for c in nuevos] == [
        (m.ines, f"Cambió la obra «{ETAPA_1}»: nombre {ETAPA_1} → Cumbres Poniente."),
        (
            m.ines,
            f"Cambió el almacén «{FRESNOS}», que surte a Los Encinos: "
            f"nombre {FRESNOS} → Los Encinos.",
        ),
        (m.ines, f"Cambió la obra «{FRESNOS}»: nombre {FRESNOS} → Los Encinos."),
    ]
    del_almacen = nuevos[1].detalle
    assert (del_almacen["almacen"], del_almacen["obra"]) == (
        almacenes.de(m.fresnos).pk,
        m.fresnos.pk,
    )


@pytest.mark.parametrize(
    "de_la_obra, del_almacen, sigue",
    [
        ("Torre (Norte) 1.5", "Torre (Norte) 1.5", True),
        ("Torre (Norte) 1.5", "Torre (Norte) 1.5 (2)", True),
        ("Torre 1.5", "Torre 1x5", False),  # el punto no es cualquier letra
    ],
)
def test_el_nombre_de_la_obra_se_compara_como_esta_escrito(m, de_la_obra, del_almacen, sigue):
    obra = crear_obra(de_la_obra)
    m.renombra(obra, del_almacen)

    _se_llama(m, obra, "Torre Sur")

    assert almacenes.de(obra).nombre == ("Torre Sur" if sigue else del_almacen)


def test_al_seguir_a_su_obra_su_propio_nombre_no_cuenta_como_ocupado(m):
    m.renombra(m.uno, "Cumbres")
    _se_llama(m, m.fresnos, "Cumbres")
    assert almacenes.de(m.fresnos).nombre == "Cumbres (2)"

    _se_llama(m, m.fresnos, "Cumbres (2)")  # ya se llama así
    assert almacenes.de(m.fresnos).nombre == "Cumbres (2)"
    _se_llama(m, m.fresnos, "CUMBRES (2)")
    assert almacenes.de(m.fresnos).nombre == "CUMBRES (2)"


def test_si_otro_almacen_ya_se_llama_asi_toma_el_siguiente_libre_y_lo_sigue(m):
    m.renombra(m.uno, "Cumbres")

    _se_llama(m, m.fresnos, "Cumbres")
    assert almacenes.de(m.fresnos).nombre == "Cumbres (2)"
    _se_llama(m, m.fresnos, "Los Encinos")
    assert almacenes.de(m.fresnos).nombre == "Los Encinos"


def test_no_sigue_a_la_obra_el_que_comparte_ni_el_que_ya_tiene_otro_nombre(m):
    comparten(m.dos, con=m.uno)
    m.renombra(m.fresnos, "Los Fresnos bodega")

    _se_llama(m, m.uno, "Cumbres Poniente")
    _se_llama(m, m.fresnos, "Los Encinos")

    assert m.catalogo() == {
        ETAPA_1: [ETAPA_2, "Cumbres Poniente"],
        "Los Fresnos bodega": ["Los Encinos"],
    }
