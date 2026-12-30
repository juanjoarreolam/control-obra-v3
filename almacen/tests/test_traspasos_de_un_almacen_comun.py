"""Traspasos de un almacén que surte a varias obras (spec #210, ticket #217): van de un almacén a
otro, no de una obra a otra; basta el permiso en una de las obras de cada lado, y lo recibido entra
a la existencia común sin ser de ninguna. A la vez, en
`test_traspasos_de_un_almacen_comun_a_la_vez.py`; los pendientes, en
`config/tests/test_pendientes_de_un_almacen_comun.py`.

El mundo (`almacen.tests.cumbres`): «Cumbres» surte a Etapa 1 y Etapa 2, con 120 bulto de cemento a
$205.00; «Los Fresnos», a otra, con 15 bulto a $190.00. Tomás edita el almacén solo en Etapa 2 y
Fabián, solo en Los Fresnos. El tabique (MAT-TAB) solo está en el presupuesto de Etapa 1."""

import re
from decimal import Decimal as D

import pytest
from django.urls import reverse

from almacen import almacenes, conexiones, libro, traspasos
from almacen.models import RenglonDeTraspaso, Traspaso
from almacen.tests.cumbres import Cumbres, Pantallas
from almacen.tests.test_libro import _insumo
from almacen.tests.test_salidas_de_un_almacen_comun import con_tabique
from almacen.unidades import Cantidad
from cuentas.acciones import Accion
from cuentas.tests.montos import muestra_monto
from obras.tests.utiles import avisos_de, crear_administrador, crear_obra, crear_usuario
from presupuesto.models import Insumo
from tests.elementos import elemento, mensajes, opciones, texto
from tests.envio import envio_al_abrir

pytestmark = pytest.mark.django_db

CUMBRES = "Cumbres (surte a Cumbres Etapa 1 y Cumbres Etapa 2)"


class Mundo(Cumbres):
    def __init__(self, client):
        super().__init__(client, con_tabique())
        self.fresnos.entra("MAT-CEM", "15", costo="190")
        self.tomas = self.quien("tomas", self.dos, Accion.EDITAR_ALMACEN)
        self.fabian = self.quien("fabian", self.fresnos, Accion.EDITAR_ALMACEN)

    def tiene(self, g, clave, cantidad, unidad="pza", costo="7", descripcion=""):
        """`cantidad` de una clave en el almacén de la obra de `g`, con la ficha de esa obra."""
        insumo = Insumo.objects.filter(obra=g.obra, clave=clave).first() or self.insumo(
            g, clave, unidad, costo, descripcion
        )
        libro.registrar_entrada(
            insumo, Cantidad(D(cantidad)), costo_unitario=D(costo), origen=g.obra, quien=self.admin
        )
        return insumo

    def destinos(self, usuario, g) -> list[tuple[str, str]]:
        pagina = self.abre(usuario, "enviar_traspaso", g.obra.pk).text
        return [o for o in opciones(elemento(pagina, "#id_almacen")) if o[0]]

    def envia(self, usuario, g, a, insumo, cantidad, **cambios):
        """Lo captura en la pantalla de la obra de `g`, hacia el almacén de la obra de `a`."""
        self.client.force_login(usuario)
        url = reverse("almacen:enviar_traspaso", args=[g.obra.pk])
        datos = envio_al_abrir(self.client, url) | {
            "almacen": almacenes.de(a.obra).pk,
            f"cantidad-{insumo.pk}": cantidad,
            f"unidad-{insumo.pk}": "",
        }
        return self.client.post(url, datos | cambios)

    def manda_a(self, g, a, cantidad="10", clave="MAT-CEM") -> Traspaso:
        """El traspaso ya enviado, sin pantalla."""
        por_enviar = traspasos.PorEnviar(g.insumo(clave), D(cantidad))
        return traspasos.enviar(g.almacenista, g.obra, a.obra, [por_enviar])

    def recibe(self, usuario, traspaso, llegan, nota="", por=""):
        (renglon,) = traspaso.renglones.all()
        datos = {f"recibida-{renglon.pk}": llegan, "nota": nota}
        return self.manda(usuario, "recibir_traspaso", traspaso.pk, por=por, **datos)


@pytest.fixture
def m(client):
    return Mundo(client)


def _cemento(m) -> list[tuple]:
    """(existencia, costo promedio) del cemento, leído desde cada etapa."""
    return [
        (libro.existencias(g.obra)[cemento.pk], libro.costos_promedio(g.obra)[cemento.pk])
        for g in (m.uno, m.dos)
        for cemento in [g.insumo("MAT-CEM")]
    ]


# --- El destino es otro almacén ----------------------------------------------------------------


def test_se_ofrecen_los_demas_almacenes_con_las_obras_que_surten(m):
    de_fresnos, de_cumbres = (str(almacenes.de(g.obra).pk) for g in (m.fresnos, m.uno))

    assert m.destinos(m.uno.almacenista, m.uno) == [(de_fresnos, "Los Fresnos")]
    assert m.destinos(m.tomas, m.dos) == [(de_fresnos, "Los Fresnos")]
    assert m.destinos(m.fabian, m.fresnos) == [(de_cumbres, CUMBRES)]


def test_un_almacen_con_otro_nombre_que_su_obra_dice_a_cual_surte(m):
    conexiones.renombrar(m.admin, almacenes.de(m.fresnos.obra), "Bodega norte")

    ((_, bodega),) = m.destinos(m.tomas, m.dos)

    assert bodega == "Bodega norte (surte a Los Fresnos)"


def test_hacia_su_propio_almacen_se_rechaza(m):
    cemento = m.uno.insumo("MAT-CEM")

    respuesta = m.envia(m.uno.almacenista, m.uno, m.dos, cemento, "5")

    assert respuesta.status_code == 200
    assert "almacen" in respuesta.context["form"].errors
    with pytest.raises(traspasos.TraspasoRechazado, match="Un traspaso va a otro almacén"):
        m.manda_a(m.uno, m.dos)
    assert not Traspaso.objects.exists()
    assert _cemento(m) == [(120, 205), (120, 205)]
    # Control: el mismo envío a Los Fresnos sí sale.
    assert m.envia(m.uno.almacenista, m.uno, m.fresnos, cemento, "5").status_code == 302
    assert _cemento(m) == [(115, 205), (115, 205)]


def test_el_envio_dice_de_que_almacen_sale(m):
    def sale(usuario, g) -> str:
        pagina = m.abre(usuario, "enviar_traspaso", g.obra.pk).text
        return texto(elemento(pagina, "[data-de-que-almacen]"))

    assert sale(m.tomas, m.dos).startswith("Sale del almacén Cumbres al enviarlo")
    assert sale(m.fabian, m.fresnos).startswith("Sale del almacén de Los Fresnos al enviarlo")


def test_la_misma_clave_no_va_dos_veces_aunque_sea_con_la_ficha_de_cada_obra(m):
    """El cemento de Etapa 1 y el de Etapa 2 son la misma existencia. La pantalla ofrece uno; el
    otro llega mandado a mano."""
    de_uno, de_dos = m.uno.insumo("MAT-CEM"), m.dos.insumo("MAT-CEM")
    arena = m.dos.insumo("MAT-ARE")

    repetido = m.envia(m.tomas, m.dos, m.fresnos, de_dos, "5", **{f"cantidad-{de_uno.pk}": "3"})

    dice = texto(elemento(repetido.text, "[data-errores-del-envio]"))
    assert "Cada insumo va una sola vez en el traspaso." in dice
    assert not Traspaso.objects.exists()
    assert _cemento(m) == [(120, 205), (120, 205)]
    # Control: con otra clave sí salen los dos renglones.
    m.envia(m.tomas, m.dos, m.fresnos, de_dos, "5", **{f"cantidad-{arena.pk}": "3"})
    assert Traspaso.objects.get().renglones.count() == 2
    assert _cemento(m) == [(115, 205), (115, 205)]


# --- Basta el permiso en una de las obras de cada lado -------------------------------------------


@pytest.mark.parametrize("a", ["uno", "dos"])
def test_tomas_recibe_lo_que_va_a_cumbres_y_quien_solo_edita_en_el_origen_no(m, a):
    traspaso = m.manda_a(m.fresnos, getattr(m, a), "8")

    assert m.abre(m.fabian, "recibir_traspaso", traspaso.pk).status_code == 403
    assert m.recibe(m.fabian, traspaso, "8").status_code == 403
    detalle = m.abre(m.tomas, "traspaso", traspaso.pk)
    assert reverse("almacen:recibir_traspaso", args=[traspaso.pk]) in elemento(
        detalle.text, "[data-recibir]"
    )
    assert "data-recibir" not in m.abre(m.fabian, "traspaso", traspaso.pk).text
    recibir = m.abre(m.tomas, "recibir_traspaso", traspaso.pk)
    assert recibir.context["obra"] == m.dos.obra
    respuesta = m.recibe(m.tomas, traspaso, "8")

    # Lo que sigue también le abre, por su obra.
    assert respuesta.url.endswith(f"?obra={m.dos.obra.pk}")
    despues = m.sigue(m.tomas, respuesta.url)
    assert despues.status_code == 200 and despues.context["obra"] == m.dos.obra
    assert mensajes(despues.text) == [f"{traspaso} recibido en Cumbres."]
    traspaso.refresh_from_db()
    assert traspaso.recibido_por == m.tomas


def test_quien_solo_ve_el_almacen_de_destino_no_recibe(m):
    traspaso = m.manda_a(m.fresnos, m.dos, "8")
    vera = m.quien("vera", m.dos, Accion.VER_ALMACEN)

    detalle = m.abre(vera, "traspaso", traspaso.pk)

    assert detalle.status_code == 200 and detalle.context["obra"] == m.dos.obra
    assert "data-recibir" not in detalle.text
    assert m.recibe(vera, traspaso, "8").status_code == 403
    # Control: si lo edita, sí.
    m.le_dan(vera, m.dos, Accion.EDITAR_ALMACEN)
    elemento(m.abre(vera, "traspaso", traspaso.pk).text, "[data-recibir]")
    assert m.recibe(vera, traspaso, "8").status_code == 302


def test_tomas_envia_desde_su_obra_lo_que_compro_la_otra_y_desde_la_otra_no(m):
    tabique = m.tiene(m.uno, "MAT-TAB", "500")

    assert m.abre(m.tomas, "enviar_traspaso", m.uno.obra.pk).status_code == 403
    a_mano = m.manda(m.tomas, "enviar_traspaso", m.uno.obra.pk, almacen="1")
    assert a_mano.status_code == 403
    respuesta = m.envia(m.tomas, m.dos, m.fresnos, tabique, "40")

    traspaso = Traspaso.objects.get()
    assert respuesta.url.endswith(f"/{traspaso.pk}/?obra={m.dos.obra.pk}")
    assert traspaso.origen == m.dos.obra
    assert mensajes(m.sigue(m.tomas, respuesta.url).text) == [f"{traspaso} enviado a Los Fresnos."]
    assert libro.existencia(tabique) == 460
    # Enviarlo no da de alta la clave en la obra que envía.
    assert not Insumo.objects.filter(obra=m.dos.obra, clave="MAT-TAB").exists()
    assert set(libro.del_origen(traspaso).values_list("obra", flat=True)) == {None}


def test_el_insumo_de_otro_almacen_mandado_a_mano_se_rechaza(m):
    teja = m.tiene(m.fresnos, "MAT-TEJ", "50")

    respuesta = m.envia(m.tomas, m.dos, m.fresnos, teja, "5")

    assert respuesta.status_code == 200
    with pytest.raises(traspasos.TraspasoRechazado, match="no es de Cumbres"):
        traspasos.enviar(m.tomas, m.dos.obra, m.fresnos.obra, [traspasos.PorEnviar(teja, D("5"))])
    assert not Traspaso.objects.exists()


def test_lo_capturado_no_se_pierde_si_la_clave_ya_la_representa_otra_ficha(m):
    """La pantalla se abrió con el tabique de Etapa 1; mientras tanto Etapa 2 lo dio de alta."""
    tabique = m.tiene(m.uno, "MAT-TAB", "500")
    url = reverse("almacen:enviar_traspaso", args=[m.dos.obra.pk])
    m.client.force_login(m.tomas)
    datos = envio_al_abrir(m.client, url) | {
        "almacen": almacenes.de(m.fresnos.obra).pk,
        f"cantidad-{tabique.pk}": "501",
    }
    _insumo(m.dos.obra, "MAT-TAB", "pza")

    rechazado = m.client.post(url, datos)

    dice = texto(elemento(rechazado.text, "[data-errores-del-envio]"))
    assert "Sale más de la existencia: hay 500 pza" in dice
    renglon = elemento(rechazado.text, f"[data-insumo={tabique.pk}]")
    assert 'value="501"' in renglon
    (fila,) = [f for f in rechazado.context["filas"] if f.insumo == tabique]
    assert fila.en_unidades[0].tope == 500
    assert m.client.post(url, datos | {f"cantidad-{tabique.pk}": "40"}).status_code == 302
    assert libro.existencia(tabique) == 460


def test_quien_ve_costos_en_cualquiera_de_las_obras_ve_el_importe(m):
    traspaso = m.manda_a(m.fresnos, m.uno, "8")
    carla = m.quien("carla", m.dos, Accion.VER_ALMACEN, Accion.VER_COSTOS)

    pagina = m.abre(carla, "traspaso", traspaso.pk).text

    assert muestra_monto(elemento(pagina, "[data-importe]"), D("1520"))  # 8 × $190.00
    assert not muestra_monto(m.abre(m.tomas, "traspaso", traspaso.pk).text, D("1520"))


# --- Lo recibido entra a la existencia común ---------------------------------------------------


def test_lo_recibido_lo_leen_las_dos_etapas_y_no_es_consumo_de_ninguna(m):
    obras = (m.uno.obra, m.dos.obra, m.fresnos.obra)
    antes = [libro.consumo(obra) for obra in obras]
    traspaso = m.manda_a(m.fresnos, m.uno, "8")
    assert _cemento(m) == [(120, 205), (120, 205)]  # en tránsito no ha entrado

    m.recibe(m.tomas, traspaso, "8")

    # (120 × 205 + 8 × 190) ÷ 128
    assert _cemento(m) == [(128, D("204.0625")), (128, D("204.0625"))]
    assert set(libro.del_origen(traspaso).values_list("obra", flat=True)) == {None}
    assert [libro.consumo(obra) for obra in obras] == antes


# --- El destino que se guarda ------------------------------------------------------------------


@pytest.mark.parametrize("vacia_primero", [True, False], ids=["vacía-antes", "vacía-después"])
def test_el_traspaso_no_ata_a_la_obra_vacia_del_destino(vacia_primero):
    """Etapa 1 se conectó por error y no tiene nada: lo que llega queda de Etapa 2, así que Etapa 1
    todavía se separa, sin importar cuál se dio de alta antes."""
    ines, quien = crear_administrador("ines"), crear_usuario("tomas")
    nombres = ["Cumbres Etapa 1", "Cumbres Etapa 2"]
    creadas = {n: crear_obra(n) for n in (nombres if vacia_primero else reversed(nombres))}
    uno, dos = (creadas[n] for n in nombres)
    fresnos = crear_obra("Los Fresnos")
    # Las fichas nacen en el orden de las obras: la de Etapa 1, también antes que la de Etapa 2.
    fichas = {obra: _insumo(obra, "MAT-CEM", "bulto") for obra in (*creadas.values(), fresnos)}
    suyo, de_fresnos = fichas[dos], fichas[fresnos]
    for insumo, cuanto in ((suyo, "20"), (de_fresnos, "15")):
        libro.registrar_entrada(
            insumo, Cantidad(D(cuanto)), costo_unitario=D("190"), origen=insumo.obra, quien=quien
        )
    conexiones.conectar(ines, uno, almacenes.de(dos))

    for a in (uno, dos):  # cualquiera de sus obras dice el mismo almacén
        traspaso = traspasos.enviar(quien, fresnos, a, [traspasos.PorEnviar(de_fresnos, D("4"))])
        (renglon,) = traspaso.renglones.all()
        assert (traspaso.destino, renglon.insumo_destino) == (dos, suyo)
        traspasos.recibir(quien, traspaso, {renglon: D("4")})

    assert libro.existencia(suyo) == 28
    with pytest.raises(conexiones.ConexionRechazada):
        conexiones.separar(ines, dos)
    conexiones.separar(ines, uno)
    assert almacenes.de(uno) != almacenes.de(dos)


def test_la_clave_que_tiene_otra_obra_del_destino_entra_por_su_ficha(m):
    """Si otra obra del destino la tiene no se da de alta en esta; si ninguna, una vez."""
    tabique = m.uno.insumo("MAT-TAB")
    m.tiene(m.fresnos, "MAT-TAB", "50")
    m.tiene(m.fresnos, "MAT-TEJ", "50", descripcion="Teja de barro")

    for clave in ("MAT-TAB", "MAT-TEJ", "MAT-TEJ"):
        m.recibe(m.tomas, m.manda_a(m.fresnos, m.dos, "10", clave), "10")

    assert libro.existencia(tabique) == 10
    assert not Insumo.objects.filter(obra=m.dos.obra, clave="MAT-TAB").exists()
    en_cumbres = Insumo.objects.filter(obra__in=[m.uno.obra, m.dos.obra], clave="MAT-TEJ")
    assert [i.descripcion for i in en_cumbres] == ["Teja de barro"]
    assert libro.existencia(en_cumbres.get()) == 20


# --- El faltante se avisa del lado que lo envió --------------------------------------------------


def test_el_faltante_de_los_fresnos_se_avisa_en_los_fresnos(m):
    raquel = m.quien("raquel", m.fresnos, Accion.VER_ALMACEN, Accion.AUTORIZAR_AJUSTES)
    traspaso = m.manda_a(m.fresnos, m.uno, "10")

    m.recibe(m.tomas, traspaso, "8", nota="Se cayeron 2 en el camino")

    liga = f"{reverse('almacen:traspaso', args=[traspaso.pk])}?obra={m.fresnos.obra.pk}"
    aviso = (
        f"tomas recibió el {traspaso} en Cumbres con faltante en 1 renglón: "
        "Se cayeron 2 en el camino"
    )
    assert avisos_de(raquel) == [(aviso, liga)]
    assert avisos_de(m.raul) == avisos_de(m.rosa) == []


def test_quien_autoriza_en_las_dos_etapas_recibe_un_solo_aviso_y_su_liga_le_abre(m):
    for usuario, g in ((m.raul, m.uno), (m.raul, m.dos), (m.rosa, m.dos)):
        m.le_dan(usuario, g, Accion.VER_ALMACEN)
    traspaso = m.manda_a(m.uno, m.fresnos, "10")

    m.recibe(m.fabian, traspaso, "9", nota="Uno roto")

    for usuario, g in ((m.raul, m.uno), (m.rosa, m.dos)):
        ((_, liga),) = avisos_de(usuario)
        assert liga.endswith(f"?obra={g.obra.pk}")
        pagina = m.sigue(usuario, liga)
        assert pagina.status_code == 200 and pagina.context["obra"] == g.obra


# --- Se ve desde todas las obras de los dos almacenes --------------------------------------------


def test_sale_una_vez_en_la_lista_de_cada_obra_de_los_dos_almacenes(m):
    traspaso = m.manda_a(m.fresnos, m.dos, "8")
    otra = m.quien("otra", None, Accion.EDITAR_ALMACEN, en=[m.uno, m.dos, m.fresnos])

    for g, dice in ((m.uno, "De Los Fresnos"), (m.dos, "De Los Fresnos"), (m.fresnos, "A Cumbres")):
        assert list(traspasos.en_transito(g.obra)) == [traspaso]
        lista = m.abre(otra, "traspasos", g.obra.pk).text
        renglon = elemento(lista, f"[data-traspaso={traspaso.pk}]")  # truena si sale dos veces
        assert dice in texto(renglon) and "En tránsito" in texto(renglon)
        (liga,) = re.findall(r'href="([^"]*)"', renglon)
        pagina = m.sigue(otra, liga)
        assert pagina.context["obra"] == g.obra
        assert "De Los Fresnos a Cumbres" in texto(elemento(pagina.text, "#contenido"))


def test_la_lista_dice_de_que_almacen_es_solo_si_comparte(m):
    de_que = "[data-de-que-almacen]"

    comun = elemento(m.abre(m.tomas, "traspasos", m.dos.obra.pk).text, de_que)
    solo = elemento(m.abre(m.fabian, "traspasos", m.fresnos.obra.pk).text, de_que)

    assert texto(comun) == "Almacén Cumbres: surte a Cumbres Etapa 1 y Cumbres Etapa 2"
    assert texto(solo) == "Almacén de Los Fresnos"


@pytest.mark.parametrize("de, a", [("fresnos", "uno"), ("uno", "fresnos")], ids=["llega", "sale"])
def test_las_ligas_del_traspaso_llevan_a_las_listas_que_abre_quien_lo_ve(m, de, a):
    """Guardado con Etapa 1 de cualquiera de los dos lados, a Tomás lo regresa a la lista de
    Etapa 2."""
    traspaso = m.manda_a(getattr(m, de), getattr(m, a), "8")
    assert m.uno.obra in (traspaso.origen, traspaso.destino)
    nogales = _Otra(crear_obra("Nogales"))
    ajena = m.quien("ajena", nogales, Accion.EDITAR_ALMACEN)

    pagina = m.abre(m.tomas, "traspaso", traspaso.pk, obra=m.uno.obra.pk)

    assert pagina.context["obra"] == m.dos.obra
    contenido = elemento(pagina.text, "#contenido")
    assert reverse("almacen:traspasos", args=[m.dos.obra.pk]) in contenido
    assert reverse("almacen:traspasos", args=[m.uno.obra.pk]) not in contenido
    # Quien no tiene nada en ninguna de las tres no lo ve; en su obra sí entra.
    assert m.abre(ajena, "traspaso", traspaso.pk).status_code == 403
    assert m.abre(ajena, "traspasos", nogales.obra.pk).status_code == 200


class _Otra:
    def __init__(self, obra):
        self.obra = obra


# --- Otra unidad y fuera de presupuestos ---------------------------------------------------------


def test_la_clave_en_otra_unidad_en_una_sola_de_las_obras_se_rechaza(m):
    varilla = m.tiene(m.fresnos, "MAT-VR8", "300", "KG", "20", "Varilla de 3/8")
    m.insumo(m.dos, "MAT-VR8", "TON", "20000", "Varilla de 3/8")

    respuesta = m.envia(m.fabian, m.fresnos, m.uno, varilla, "100")

    dice = texto(elemento(respuesta.text, "[data-errores-del-envio]"))
    assert "la clave MAT-VR8 en Cumbres Etapa 2 está en TON y aquí en KG" in dice
    assert not Traspaso.objects.exists()
    assert libro.existencia(varilla) == 300
    # Control: la que ninguna tiene sí sale.
    teja = m.tiene(m.fresnos, "MAT-TEJ", "50")
    assert m.envia(m.fabian, m.fresnos, m.uno, teja, "5").status_code == 302


def test_se_senala_solo_lo_que_no_presupuesta_ninguna_obra_del_destino(m):
    m.tiene(m.fresnos, "MAT-TAB", "50")
    m.tiene(m.fresnos, "MAT-TEJ", "50", descripcion="Teja de barro")
    # Etapa 2 ya tiene la ficha del tabique, sin presupuestarlo.
    _insumo(m.dos.obra, "MAT-TAB", "pza")
    por_enviar = [
        traspasos.PorEnviar(m.fresnos.insumo(clave), D("10")) for clave in ("MAT-TAB", "MAT-TEJ")
    ]
    traspaso = traspasos.enviar(m.fabian, m.fresnos.obra, m.dos.obra, por_enviar)
    tabique, teja = traspaso.renglones.order_by("pk")

    ninguno = "No está en los presupuestos de Cumbres Etapa 1 y Cumbres Etapa 2"
    for guardada in (m.uno, m.dos):  # da igual cuál de las dos guarde el traspaso
        Traspaso.objects.update(destino=guardada.obra)
        pagina = m.abre(m.tomas, "traspaso", traspaso.pk).text
        assert ninguno in texto(elemento(pagina, f"[data-renglon={teja.pk}]"))
        assert "presupuestos" not in texto(elemento(pagina, f"[data-renglon={tabique.pk}]"))


# --- Los de antes --------------------------------------------------------------------------------


def test_un_traspaso_de_antes_de_conectar_la_otra_etapa_se_ve_igual(client):
    ines = crear_administrador("ines")
    fresnos, uno, dos = (
        crear_obra(n) for n in ("Los Fresnos", "Cumbres Etapa 1", "Cumbres Etapa 2")
    )
    cemento = _insumo(fresnos, "MAT-CEM", "bulto")
    libro.registrar_entrada(
        cemento, Cantidad(D("15")), costo_unitario=D("190"), origen=fresnos, quien=ines
    )
    traspaso = traspasos.enviar(ines, fresnos, uno, [traspasos.PorEnviar(cemento, D("10"))])
    (renglon,) = traspaso.renglones.all()
    traspasos.recibir(ines, traspaso, {renglon: D("8")}, nota="Se cayeron 2")

    def como_quedo():
        return (
            Traspaso.objects.values().get(),
            RenglonDeTraspaso.objects.values().get(),
            list(libro.del_origen(traspaso).order_by("pk").values()),
        )

    antes = como_quedo()
    conexiones.conectar(ines, dos, almacenes.de(uno))

    assert como_quedo() == antes
    m = Pantallas(client, ines)
    carla = m.quien("carla", _Otra(dos), Accion.EDITAR_ALMACEN, Accion.VER_COSTOS)
    lista = m.abre(carla, "traspasos", dos.pk).text
    assert "Con faltante" in texto(elemento(lista, f"[data-traspaso={traspaso.pk}]"))
    contenido = elemento(m.abre(carla, "traspaso", traspaso.pk).text, "#contenido")
    dice = texto(elemento(contenido, f"[data-renglon={renglon.pk}]"))
    assert "10 bulto" in dice and "Llegó 8 bulto" in dice and "Faltó 2 bulto" in dice
    assert muestra_monto(elemento(contenido, "[data-costo-promedio]"), D("190"))
    assert muestra_monto(elemento(contenido, "[data-importe]"), D("1900"))
    assert "Se cayeron 2" in contenido and "Recibió ines" in texto(contenido)
