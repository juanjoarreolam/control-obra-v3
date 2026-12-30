"""Salidas de un almacén que surte a varias obras (spec #210, ticket #214): la nueva salida de cada
obra ofrece todo lo que hay en él, se carga a una partida de esa obra al costo promedio común y
cuenta en su consumo. La clave que la obra no tiene se da de alta en ella al sacarla. A la vez, en
`test_salidas_de_un_almacen_comun_a_la_vez.py`; el pedido y las requisiciones, en
`compras/tests/test_salidas_en_un_almacen_comun.py`.

El almacén «Cumbres» surte a Cumbres Etapa 1 y Cumbres Etapa 2; «Los Fresnos», solo a Los Fresnos.
Etapa 1 recibió 100 bulto de cemento a $200.00 y Etapa 2, 20 a $230.00: hay 120 a $205.00. El
tabique (MAT-TAB) solo está en Etapa 1, donde Muros de cada edificio lleva 80 pza."""

import re
import uuid
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import almacenes, conexiones, libro, salidas, unidades
from almacen.tests.salida_una_vez import (
    YA_ENVIADA,
    a_la_partida,
    a_varios_conceptos,
    abierta,
    en_la_salida,
    errores,
)
from almacen.tests.test_libro import _insumo
from almacen.tests.test_salidas import obra_con_almacen
from almacen.unidades import Cantidad
from cuentas import doble_envio
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from presupuesto.models import Insumo
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import archivo_sintetico
from tests.almacen_compartido import comparten
from tests.elementos import elemento, elementos, mensajes, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

NO_ESTA = "No está en los presupuestos de Cumbres Etapa 2"


def con_tabique(unidad: str = "pza") -> bytes:
    """El sintético con 2 de tabique por m2 de muro: 80 en Muros de cada edificio."""
    recurso, linea = opus_sintetico.recurso, opus_sintetico.linea
    return archivo_sintetico(
        recursos=[
            *opus_sintetico.recursos(),
            recurso(103, "MAT-TAB", "Tabique rojo", unidad, 1, "0"),
        ],
        componentes=[*opus_sintetico.componentes(), linea(701, 103, "2", "0")],
    )


class Mundo:
    """Las tres obras. Tomás es almacenista de todas y Carla ve costos en las dos etapas."""

    def __init__(self, client):
        self._client = client
        self.uno = obra_con_almacen("Cumbres Etapa 1", con_tabique())
        self.dos = obra_con_almacen("Cumbres Etapa 2")
        self.fresnos = obra_con_almacen("Los Fresnos")
        comparten(self.dos.obra, con=self.uno.obra)
        conexiones.renombrar(crear_administrador("ines"), almacenes.de(self.uno.obra), "Cumbres")
        self.tomas, self.carla = crear_usuario("tomas"), crear_usuario("carla")
        for g in (self.uno, self.dos, self.fresnos):
            asignar(self.tomas, "almacenista", g.obra)
            asignar(self.carla, "compras", g.obra)
        self.cemento, self.cemento_2 = self.uno.insumo("MAT-CEM"), self.dos.insumo("MAT-CEM")
        self.tabique = self.uno.insumo("MAT-TAB")

    def abre(self, url, quien=None):
        self._client.force_login(quien or self.tomas)
        return self._client.get(url)

    def paso(self, g, **consulta):
        """Un paso de la nueva salida de la obra de `g`."""
        url = reverse("almacen:nueva_salida", args=[g.obra.pk])
        return self.abre(url + "?" + "&".join(f"{k}={v}" for k, v in consulta.items()))

    def captura(self, g, insumo, partida, cantidad, **mas) -> tuple[str, dict]:
        """La captura de la salida a `partida`, abierta y sin mandar: a dónde va y qué manda."""
        self._client.force_login(self.tomas)
        url = a_la_partida(g, insumo, partida)
        return url, abierta(self._client, url, {"cantidad": cantidad, **mas})

    def manda(self, url, envio):
        """Lo manda Tomás."""
        self._client.force_login(self.tomas)
        return self._client.post(url, envio, follow=True)

    def saca(self, g, insumo, partida, cantidad, **mas):
        """Tomás saca `cantidad` a `partida` en la pantalla de la obra de `g`."""
        return self.manda(*self.captura(g, insumo, partida, cantidad, **mas))

    def lee(self, g, clave="MAT-CEM") -> list[str]:
        """La existencia y el importe de `clave` en Existencias de la obra de `g`."""
        pagina = self.abre(reverse("almacen:existencias", args=[g.obra.pk]), self.carla).text
        for fila in elementos(pagina, "[data-existencia]"):
            celdas = [texto(celda) for celda in re.findall(r"<td\b.*?</td>", fila, re.S)]
            if celdas[1] == clave:
                return [celdas[2], celdas[4]]
        return []


@pytest.fixture
def m(client):
    return Mundo(client)


@pytest.fixture
def con_cemento(m):
    m.uno.entra("MAT-CEM", "100", costo="200")
    m.dos.entra("MAT-CEM", "20", costo="230")
    return m


@pytest.fixture
def con_tabiques(m):
    m.uno.entra("MAT-TAB", "500", costo="7")
    return m


def _ofrece(respuesta) -> dict[int, str]:
    """{pk del insumo: su renglón} de los que ofrece la nueva salida."""
    filas = elementos(respuesta.text, "[data-insumo]")
    return {int(re.search(r'data-insumo="(\d+)"', fila)[1]): texto(fila) for fila in filas}


def _registradas(g) -> list[tuple]:
    """(clave, partida, cantidad, ¿fuera de explosión?) de las salidas de la obra, en su orden."""
    return [
        (s.insumo.clave, s.partida, s.cantidad, s.fuera_de_explosion)
        for s in salidas.de_la_obra(g.obra).order_by("pk")
    ]


# --- La clave que la obra no tiene ---------------------------------------------------------------


def test_etapa_2_saca_el_tabique_que_no_tiene_y_queda_fuera_de_explosion(con_tabiques):
    m = con_tabiques

    ofrecidos = _ofrece(m.paso(m.dos))
    assert ofrecidos.keys() == {m.tabique.pk}
    assert "Hay 500 pza" in ofrecidos[m.tabique.pk]
    assert NO_ESTA in ofrecidos[m.tabique.pk]

    registrada = m.saca(m.dos, m.tabique, m.dos.muros(1), "40")

    (salida,) = salidas.de_la_obra(m.dos.obra)
    assert registrada.redirect_chain == [(reverse("almacen:salida", args=[salida.pk]), 302)]
    assert "Fuera de explosión" in texto(elemento(registrada.text, "#contenido"))
    assert _registradas(m.dos) == [("MAT-TAB", m.dos.muros(1), D("40"), True)]
    assert _registradas(m.uno) == []
    assert m.lee(m.uno, "MAT-TAB")[0] == m.lee(m.dos, "MAT-TAB")[0] == "460 pza"


def test_la_ficha_que_nace_es_como_la_de_la_otra_obra(con_tabiques):
    m = con_tabiques
    Insumo.objects.filter(pk=m.tabique.pk).update(costo=D("6.5"), naturaleza="Materiales de muro")

    m.saca(m.dos, m.tabique, m.dos.muros(1), "40")

    datos = ("clave", "descripcion", "unidad", "tipo", "naturaleza", "costo")
    del_uno, del_dos = (
        Insumo.objects.values_list(*datos).get(obra=g.obra, clave="MAT-TAB") for g in (m.uno, m.dos)
    )
    assert del_dos == del_uno
    assert del_dos[-2:] == ("Materiales de muro", D("6.5"))
    # Ya con la clave en la obra, y todavía fuera de sus presupuestos, lo sigue diciendo.
    ((ofrecido, renglon),) = _ofrece(m.paso(m.dos)).items()
    assert (ofrecido, NO_ESTA in renglon) == (m.dos.insumo("MAT-TAB").pk, True)


def test_cada_paso_dice_que_no_esta_en_sus_presupuestos_y_de_que_almacen_sale(con_cemento):
    m = con_cemento
    m.uno.entra("MAT-TAB", "500", costo="7")

    def pasos(g, insumo) -> list[str]:
        muros = g.muros(1).pk
        return [
            m.paso(g, insumo=insumo.pk).text,
            m.paso(g, insumo=insumo.pk, p=muros).text,
        ]

    for pagina in pasos(m.dos, m.tabique):
        assert texto(elemento(pagina, "[data-fuera-de-presupuestos]")) == NO_ESTA
    # Control: lo que sí está en los presupuestos de la obra no lleva la nota.
    for pagina in [*pasos(m.dos, m.cemento_2), *pasos(m.uno, m.tabique)]:
        assert "data-fuera-de-presupuestos" not in pagina
    de_la_captura = texto(elemento(pasos(m.dos, m.tabique)[1], "[data-captura]"))
    assert "500 pza" in de_la_captura and "Almacén Cumbres" in de_la_captura
    renglones = _ofrece(m.paso(m.dos))
    assert {pk: NO_ESTA in r for pk, r in renglones.items()} == {
        m.cemento_2.pk: False,
        m.tabique.pk: True,
    }


def test_sacar_mas_tabique_del_que_hay_no_deja_la_clave_en_la_obra(con_tabiques):
    m = con_tabiques

    rechazada = m.saca(m.dos, m.tabique, m.dos.muros(1), "501")

    assert any("hay 500 pza" in error for error in errores(rechazada))
    assert not Insumo.objects.filter(obra=m.dos.obra, clave="MAT-TAB").exists()
    assert _registradas(m.dos) == []
    # Control: 500 sí salen, y entonces la obra ya la tiene.
    m.saca(m.dos, m.tabique, m.dos.muros(1), "500")
    assert Insumo.objects.filter(obra=m.dos.obra, clave="MAT-TAB").exists()


def test_el_tabique_en_una_partida_que_lo_lleva_sale_sin_marca(con_tabiques):
    m = con_tabiques

    m.saca(m.uno, m.tabique, m.uno.muros(1), "40")

    assert _registradas(m.uno) == [("MAT-TAB", m.uno.muros(1), D("40"), False)]
    assert m.lee(m.dos, "MAT-TAB")[0] == "460 pza"


def test_dos_capturas_abiertas_antes_de_que_la_obra_tuviera_la_clave_registran_las_dos(
    con_tabiques,
):
    m = con_tabiques
    una = m.captura(m.dos, m.tabique, m.dos.muros(1), "40")
    otra = m.captura(m.dos, m.tabique, m.dos.muros(2), "30")

    m.manda(*una)
    m.manda(*otra)

    assert _registradas(m.dos) == [
        ("MAT-TAB", m.dos.muros(1), D("40"), True),
        ("MAT-TAB", m.dos.muros(2), D("30"), True),
    ]
    assert {s.insumo for s in salidas.de_la_obra(m.dos.obra)} == {m.dos.insumo("MAT-TAB")}
    assert m.lee(m.uno, "MAT-TAB")[0] == "430 pza"


def test_la_captura_abierta_antes_de_que_se_acabara_conserva_lo_escrito(m):
    m.uno.entra("MAT-TAB", "40", costo="7")
    una = m.captura(m.dos, m.tabique, m.dos.muros(1), "40")
    otra = m.captura(m.dos, m.tabique, m.dos.muros(2), "30", nota="Para el pretil")

    m.manda(*una)
    rechazada = m.manda(*otra)

    assert any("hay 0 pza" in error for error in errores(rechazada))
    captura = elemento(rechazada.text, "[data-captura]")
    assert 'value="30"' in captura and "Para el pretil" in captura
    assert _registradas(m.dos) == [("MAT-TAB", m.dos.muros(1), D("40"), True)]


def test_el_tabique_sale_en_una_unidad_de_compra(con_tabiques):
    m = con_tabiques
    millar = unidades.definir(m.tomas, m.tabique, "millar", D("1000"))

    m.saca(m.dos, m.tabique, m.dos.muros(1), "0.04", unidad=millar.pk)

    (salida,) = salidas.de_la_obra(m.dos.obra)
    assert (salida.unidad, salida.cantidad, salida.cantidad_en_opus) == ("millar", D("0.04"), 40)
    assert m.lee(m.uno, "MAT-TAB")[0].startswith("460 pza")


def test_quien_solo_esta_en_etapa_2_convierte_el_tabique_y_no_le_da_de_alta_unidades(con_tabiques):
    m = con_tabiques
    unidades.definir(m.tomas, m.tabique, "millar", D("1000"))
    (millar,) = unidades.de(m.tabique)
    rosa, luis = crear_usuario("rosa"), crear_usuario("luis")
    asignar(rosa, "almacenista", m.dos.obra)
    asignar(luis, "almacenista", m.fresnos.obra)

    def convierte(quien):
        url = reverse("almacen:convertir_unidad", args=[m.tabique.pk])
        return m.abre(f"{url}?de={millar.pk}&a=&decimales=4&cantidad=0.04", quien)

    assert convierte(rosa).json() == {"nombre": "pza", "cantidad": "40"}
    assert convierte(luis).status_code == 403
    # Dar de alta una unidad sigue siendo de la obra del insumo.
    alta = reverse("almacen:catalogo_de_unidades", args=[m.tabique.pk])
    assert m.abre(alta, rosa).status_code == 403
    assert m.abre(alta, m.tomas).status_code == 200


# --- Un formulario registra una sola vez, también con la ficha de la otra obra --------------------


def test_la_misma_captura_mandada_dos_veces_saca_el_tabique_una_vez(con_tabiques):
    m = con_tabiques
    captura = m.captura(m.dos, m.tabique, m.dos.muros(1), "40")

    m.manda(*captura)
    segundo = m.manda(*captura)

    (salida,) = salidas.de_la_obra(m.dos.obra)
    assert en_la_salida(segundo, salida)
    assert mensajes(segundo.text) == [YA_ENVIADA[0]]
    assert libro.existencia(m.tabique) == D("460")


def test_el_mismo_envio_a_varios_conceptos_con_la_ficha_de_cada_obra_saca_una_vez(con_tabiques):
    """En el dominio: la pantalla a varios conceptos solo se abre con la ficha de su obra."""
    m = con_tabiques
    token = uuid.uuid4()
    reparto = {m.dos.muros(1): D("40"), m.dos.muros(2): D("30")}

    def envia(tabique):
        salidas.registrar_envio(
            m.tomas, tabique, reparto, obra=m.dos.obra, recibe="Don Chuy", token=token
        )

    envia(m.tabique)
    for tabique in (m.tabique, m.dos.insumo("MAT-TAB")):  # Etapa 2 ya tiene la suya
        with pytest.raises(doble_envio.YaSeEnvio):
            envia(tabique)

    assert [s[2] for s in _registradas(m.dos)] == [D("40"), D("30")]
    assert libro.existencia(m.tabique) == D("430")


# --- El costo es de la obra que usa el material --------------------------------------------------


def test_cada_obra_consume_lo_que_saco_al_costo_comun_y_lee_lo_que_queda(con_cemento):
    m = con_cemento

    m.saca(m.dos, m.cemento_2, m.dos.muros(1), "50")
    m.saca(m.uno, m.cemento, m.uno.muros(1), "60")

    del_dos, del_uno = m.dos.muros(1), m.uno.muros(1)
    assert libro.consumo(m.dos.obra) == {(del_dos.pk, del_dos.lote_id): D("10250")}
    assert libro.consumo(m.uno.obra) == {(del_uno.pk, del_uno.lote_id): D("12300")}
    assert m.lee(m.uno) == m.lee(m.dos) == ["10 bulto", "$2,050.00"]
    # Cada obra lista solo las suyas.
    assert [s[2] for s in _registradas(m.uno)] == [D("60")]
    assert [s[2] for s in _registradas(m.dos)] == [D("50")]


# --- Entre todas no se rebasa la existencia -------------------------------------------------------


@pytest.mark.parametrize("etapa", ["uno", "dos"])
def test_ninguna_obra_saca_mas_de_lo_que_hay_entre_todas(m, etapa):
    m.uno.entra("MAT-CEM", "10")
    g = getattr(m, etapa)

    rechazada = m.saca(g, g.insumo("MAT-CEM"), g.muros(1), "11")

    assert any("hay 10 bulto" in error for error in errores(rechazada))
    assert _registradas(g) == []

    m.saca(g, g.insumo("MAT-CEM"), g.muros(1), "10")

    assert [s[2] for s in _registradas(g)] == [D("10")]
    assert libro.existencias(m.uno.obra) == libro.existencias(m.dos.obra) == {}


@pytest.fixture
def requisitadas_por_etapa_2(m):
    """Los insumos de Etapa 2 llegaron con requisiciones a Muros de los edificios 1 y 2, y los de
    Etapa 1, a su Cimentación del edificio 3."""
    a_donde = {
        m.uno.obra.pk: [m.uno.cimentacion(3)],
        m.dos.obra.pk: [m.dos.muros(1), m.dos.muros(2)],
    }
    salidas.registrar_propuestas("comun", lambda insumo: a_donde[insumo.obra_id])
    yield
    salidas.registrar_propuestas("comun", None)


@pytest.mark.usefixtures("requisitadas_por_etapa_2")
def test_el_envio_a_varios_conceptos_no_rebasa_la_existencia_comun(m, client):
    m.uno.entra("MAT-CEM", "10")
    client.force_login(m.tomas)
    url = a_varios_conceptos(m.dos, m.cemento_2)

    def envia(a_muros_1, a_muros_2):
        campos = {f"cantidad-{m.dos.muros(1).pk}": a_muros_1}
        campos[f"cantidad-{m.dos.muros(2).pk}"] = a_muros_2
        return m.manda(url, abierta(client, url, campos))

    rechazado = envia("6", "5")

    assert any("salen 11 bulto y hay 10 bulto" in error for error in errores(rechazado))
    assert _registradas(m.dos) == []

    envia("6", "4")

    # Muros explota 4 bulto: el primero la rebasa y el segundo, no.
    assert _registradas(m.dos) == [
        ("MAT-CEM", m.dos.muros(1), D("6"), True),
        ("MAT-CEM", m.dos.muros(2), D("4"), False),
    ]


@pytest.mark.usefixtures("requisitadas_por_etapa_2")
def test_de_la_clave_que_la_obra_no_tiene_no_se_proponen_partidas_de_la_otra(con_tabiques):
    m = con_tabiques

    de_dos, de_uno = m.paso(m.dos, insumo=m.tabique.pk), m.paso(m.uno, insumo=m.tabique.pk)

    assert "almacen/salida_partida.html" in [t.name for t in de_dos.templates]
    assert elementos(de_dos.text, "[data-propuesta]") == []
    # Control: en Etapa 1, que sí la requisitó, sale su partida.
    (concepto,) = elementos(de_uno.text, "[data-concepto]")
    assert "Cimentación · Entrega de Edificio 3" in texto(concepto)
    # Cuando Etapa 2 ya la tiene, un enlace viejo, con el insumo de Etapa 1, propone las suyas.
    m.saca(m.dos, m.tabique, m.dos.muros(3), "40")
    conceptos = elementos(m.paso(m.dos, insumo=m.tabique.pk).text, "[data-concepto]")
    assert len(conceptos) == 2 and all("Muros" in texto(c) for c in conceptos)


def test_el_envio_da_de_alta_la_clave_que_la_obra_no_tiene(con_tabiques):
    m = con_tabiques
    reparto = {m.dos.muros(1): D("40"), m.dos.muros(2): D("461")}

    with pytest.raises(salidas.SalidaRechazada, match="hay 500 pza"):
        salidas.registrar_envio(m.tomas, m.tabique, reparto, obra=m.dos.obra, recibe="Don Chuy")
    assert not Insumo.objects.filter(obra=m.dos.obra, clave="MAT-TAB").exists()

    reparto[m.dos.muros(2)] = D("30")
    salidas.registrar_envio(m.tomas, m.tabique, reparto, obra=m.dos.obra, recibe="Don Chuy")

    assert [(s[1], s[2], s[3]) for s in _registradas(m.dos)] == [
        (m.dos.muros(1), D("40"), True),
        (m.dos.muros(2), D("30"), True),
    ]
    assert libro.existencia(m.tabique) == D("430")


# --- La partida es de la obra de la salida --------------------------------------------------------


def test_una_salida_de_etapa_2_a_una_partida_de_etapa_1_no_saca_nada(con_cemento):
    m = con_cemento
    url, envio = m.captura(m.dos, m.cemento_2, m.dos.muros(1), "5")
    ajena = m.uno.muros(1)

    m.manda(url.replace(f"&p={m.dos.muros(1).pk}", f"&p={ajena.pk}"), envio)
    with pytest.raises(salidas.SalidaRechazada, match="es de otra obra"):
        salidas.registrar(m.tomas, m.cemento, ajena, D("5"), obra=m.dos.obra, recibe="Don Chuy")
    with pytest.raises(salidas.SalidaRechazada, match="es de otra obra"):
        salidas.registrar_envio(
            m.tomas, m.cemento, {ajena: D("5")}, obra=m.dos.obra, recibe="Don Chuy"
        )

    assert _registradas(m.uno) == _registradas(m.dos) == []
    assert m.lee(m.dos)[0] == "120 bulto"
    # Control: el mismo envío, a la partida de Etapa 2, sale.
    m.manda(url, envio)
    assert _registradas(m.dos) == [("MAT-CEM", m.dos.muros(1), D("5"), True)]


def test_un_insumo_de_otro_almacen_no_sale(con_cemento):
    m = con_cemento
    clavo = _insumo(m.fresnos.obra, "MAT-CLA", "kg")
    del_otro = m.fresnos.entra("MAT-CEM", "15", costo="190")

    for ajeno in (clavo, del_otro):
        assert "almacen/salida_insumo.html" in [
            t.name for t in m.paso(m.dos, insumo=ajeno.pk).templates
        ]
        with pytest.raises(salidas.SalidaRechazada, match="no está en el almacén de Cumbres"):
            salidas.registrar(
                m.tomas, ajeno, m.dos.muros(1), D("1"), obra=m.dos.obra, recibe="Don Chuy"
            )
    assert _registradas(m.dos) == []
    assert not Insumo.objects.filter(obra=m.dos.obra, clave="MAT-CLA").exists()


# --- Cada quien da salida solo donde edita el almacén ---------------------------------------------


def test_quien_edita_el_almacen_solo_en_etapa_1_no_saca_ni_devuelve_en_etapa_2(con_cemento):
    m = con_cemento
    m.saca(m.dos, m.cemento_2, m.dos.muros(1), "50")
    (de_etapa_2,) = salidas.de_la_obra(m.dos.obra)
    url, envio = m.captura(m.dos, m.cemento_2, m.dos.muros(1), "5")
    m.tomas.asignaciones.exclude(obra=m.uno.obra).delete()

    assert m.manda(url, envio).status_code == 403
    assert m.paso(m.dos).status_code == 403
    devolver = reverse("almacen:devolver", args=[de_etapa_2.pk])
    assert m.manda(devolver, {"cantidad": "8"}).status_code == 403
    m.saca(m.uno, m.cemento, m.uno.muros(1), "60")

    assert [s[2] for s in _registradas(m.uno)] == [D("60")]
    assert [s[2] for s in _registradas(m.dos)] == [D("50")]
    assert not de_etapa_2.devoluciones.exists()


# --- Lo que regresa del frente --------------------------------------------------------------------


def test_lo_que_regresa_se_resta_a_la_obra_que_lo_uso(con_cemento, client):
    m = con_cemento
    m.saca(m.dos, m.cemento_2, m.dos.muros(1), "50")
    m.saca(m.uno, m.cemento, m.uno.muros(1), "60")
    (salida,) = salidas.de_la_obra(m.dos.obra)

    def devuelve(cantidad):
        envio = envio_al_abrir(client, reverse("almacen:salida", args=[salida.pk]))
        url = reverse("almacen:devolver", args=[salida.pk])
        return m.manda(url, envio | {"cantidad": cantidad})

    rechazada = devuelve("51")
    assert "Quedan 50 bulto por devolver" in " ".join(mensajes(rechazada.text))
    assert libro.existencia(m.cemento) == D("10")

    devuelve("8")

    assert m.lee(m.uno) == m.lee(m.dos) == ["18 bulto", "$3,690.00"]
    assert sum(libro.consumo(m.dos.obra).values()) == D("8610")
    assert sum(libro.consumo(m.uno.obra).values()) == D("12300")


# --- Un almacén de una sola obra ------------------------------------------------------------------


def test_en_un_almacen_de_una_sola_obra_la_salida_es_la_de_hoy(con_cemento):
    m = con_cemento
    cemento = m.fresnos.entra("MAT-CEM", "15", costo="190")
    # Llegó por un traspaso: no está en los presupuestos de Los Fresnos.
    clavo = _insumo(m.fresnos.obra, "MAT-CLA", "kg")
    libro.registrar_entrada(
        clavo, Cantidad(D("3")), costo_unitario=D("40"), origen=m.fresnos.obra, quien=m.tomas
    )

    pagina = m.paso(m.fresnos)

    assert _ofrece(pagina).keys() == {cemento.pk, clavo.pk}
    for insumo in (cemento, clavo):
        captura = m.paso(m.fresnos, insumo=insumo.pk, p=m.fresnos.muros(1).pk).text
        assert "Almacén de Los Fresnos" in texto(elemento(captura, "[data-captura]"))
        for html in (pagina.text, m.paso(m.fresnos, insumo=insumo.pk).text, captura):
            assert "data-fuera-de-presupuestos" not in html
