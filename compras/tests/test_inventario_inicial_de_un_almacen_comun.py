"""El inventario inicial de un almacén que surte a varias obras (spec #210, ticket #216; ADR 0016,
enmienda del 2026-12-29): entran todas, y al autorizarlo cada diferencia se reparte entre ellas. El
sobrante, según lo que cada una compró antes de la app, y se le descuenta de sus compras previas; el
faltante, según lo que recibió, y es su consumo previo.

El almacén «Cumbres» surte a Cumbres Etapa 1 y Cumbres Etapa 2; «Los Fresnos», solo a Los Fresnos.
El cemento (MAT-CEM) va en bulto y la arena (MAT-ARE) en m3. Todas en curso y sin movimientos."""

import datetime
import re
from decimal import Decimal as D
from decimal import localcontext

import pytest
from django.urls import reverse
from django.utils import timezone

from almacen import almacenes, conexiones, conteos, libro, reparto, salidas, traspasos
from almacen.models import Conteo, EstadoDeConteo, ParteDelInventarioInicial
from almacen.tests.inventario_inicial import direccion_de, hacer_inventario_inicial
from almacen.unidades import Cantidad
from compras import devoluciones, pedidos, previas
from compras.models import EstadoDePedido
from compras.tests.utiles import (
    arboleda,
    constructora_robledo,
    pedido_de_cemento,
    recibido_entero,
)
from obras import avisos
from obras.tests.utiles import asignar, crear_administrador, crear_usuario
from presupuesto.models import Insumo
from tests import hilos
from tests.almacen_compartido import comparten
from tests.elementos import elemento, texto

pytestmark = pytest.mark.django_db

ETAPA_1, ETAPA_2 = "Cumbres Etapa 1", "Cumbres Etapa 2"
EN_AGOSTO = datetime.date(2026, 8, 14)
UNIDADES = {"MAT-CEM": "bulto", "MAT-ARE": "m3"}
FOTO = b"\xff\xd8\xff remision 4471"
NADA = D(0)
SE_CAPTURA = "El inventario inicial se está capturando."


class Cumbres:
    def __init__(self, *, conectadas=True):
        self.uno = arboleda(obra=ETAPA_1, sufijo="-1")
        self.dos = arboleda(obra=ETAPA_2, sufijo="-2")
        self.ines, self.tomas = crear_administrador("ines"), crear_usuario("tomas")
        for g in (self.uno, self.dos):
            asignar(self.tomas, "almacenista", g.obra)
        if conectadas:
            comparten(self.dos.obra, con=self.uno.obra)
        conexiones.renombrar(self.ines, almacenes.de(self.uno.obra), "Cumbres")

    def conecta_etapa_2(self) -> None:
        conexiones.conectar(self.ines, self.dos.obra, almacenes.de(self.uno.obra))

    def insumo(self, g, clave, unidad, costo) -> Insumo:
        """Uno que el presupuesto sintético no trae, con su costo de Opus en esa obra."""
        return Insumo.objects.create(
            obra=g.obra,
            clave=clave,
            descripcion=f"Insumo {clave}",
            unidad=unidad,
            tipo=1,
            naturaleza="Material",
            costo=D(costo),
        )

    def compro(self, g, clave, cantidad, precio, partida=None, fecha=EN_AGOSTO) -> None:
        datos = {
            "clave": clave,
            "cantidad": D(cantidad),
            "unidad": UNIDADES[clave],
            "precio": D(precio),
            "fecha": fecha,
        }
        if partida is not None:
            datos["partida"] = partida
        previas.guardar(g.compras, g.obra, datos)

    def recibe(self, g, clave, cantidad, costo="300") -> None:
        libro.registrar_entrada(
            g.insumo(clave),
            Cantidad(D(cantidad)),
            costo_unitario=D(costo),
            origen=g.obra,
            quien=self.tomas,
        )

    def devuelve(self, g, clave, cantidad) -> None:
        """Al proveedor: sale sin partida."""
        libro.registrar_salida(
            g.insumo(clave), Cantidad(D(cantidad)), origen=g.obra, quien=self.tomas
        )

    def cuenta(self, contado: dict[str, str], g=None) -> Conteo:
        """El inventario inicial abierto desde la obra de `g` (la de Etapa 1), contado y enviado."""
        g = g or self.uno
        conteo = conteos.crear_inventario_inicial(self.tomas, g.obra)
        for clave, cantidad in contado.items():
            ficha = Insumo.objects.filter(
                clave=clave, obra__in=almacenes.obras(conteo.almacen)
            ).first()
            conteos.contar(self.tomas, conteos.agregar(self.tomas, conteo, ficha), D(cantidad))
        conteos.terminar(self.tomas, conteo)
        return conteo

    def inventario(self, contado: dict[str, str], g=None) -> Conteo:
        """El mismo, ya autorizado."""
        conteo = self.cuenta(contado, g)
        if conteo.estado == EstadoDeConteo.POR_AUTORIZAR:
            conteos.autorizar(direccion_de(conteo.obra), conteo)
        return conteo

    def existencia(self, clave) -> tuple[D, D]:
        """La cantidad y el costo promedio, los mismos desde las dos."""
        una, otra = (
            (libro.existencia(g.insumo(clave)), libro.costo_promedio(g.insumo(clave)))
            for g in (self.uno, self.dos)
        )
        assert una == otra
        return una


@pytest.fixture
def m():
    return Cumbres()


def _hoy() -> datetime.date:
    return timezone.localdate()


def _de_las_previas(g) -> D:
    """El consumo previo de la obra que viene de sus compras previas."""
    importes = previas.importes(g.obra, _hoy())
    return importes.con_partida + importes.sin_partida


def _del_faltante(g) -> D:
    return libro.consumo(g.obra).get((None, None), NADA)


def _consumido(g) -> D:
    return sum(libro.consumo(g.obra).values(), _de_las_previas(g))


def _partes(clave) -> dict[str, D]:
    """Lo que le tocó a cada obra de las diferencias de esa clave."""
    partes = ParteDelInventarioInicial.objects.filter(movimiento__insumo__clave=clave)
    return dict(partes.values_list("obra__nombre", "cantidad"))


def _cuadre(m) -> dict[str, D]:
    """El del almacén, con lo de las dos obras; antes, que cierra."""
    del_libro = libro.cuadre(m.uno.obra, _hoy())
    de_cada_una = [previas.importes(g.obra, _hoy()) for g in (m.uno, m.dos)]
    compras_previas = sum(i.comprado for i in de_cada_una)
    ajustes = del_libro.ajustes - sum(i.descontado for i in de_cada_una)
    consumido = _consumido(m.uno) + _consumido(m.dos)
    entro = del_libro.comprado + compras_previas + del_libro.traspasos + ajustes
    assert entro - del_libro.en_almacen == consumido
    return {
        "compras previas": compras_previas,
        "ajustes": ajustes,
        "en almacén": del_libro.en_almacen,
        "consumido": consumido,
    }


# --- El sobrante, según lo que cada obra compró antes de la app -------------------------------


def test_el_sobrante_es_de_cada_obra_segun_lo_que_compro(m):
    m.compro(m.uno, "MAT-CEM", 300, 190)
    m.compro(m.dos, "MAT-CEM", 100, 210)

    m.inventario({"MAT-CEM": "40"})

    assert m.existencia("MAT-CEM") == (D(40), D(195))
    assert _partes("MAT-CEM") == {ETAPA_1: D(30), ETAPA_2: D(10)}
    assert (_de_las_previas(m.uno), _de_las_previas(m.dos)) == (D("51150"), D("19050"))
    assert _cuadre(m) == {
        "compras previas": D(78000),
        "ajustes": 0,
        "en almacén": D(7800),
        "consumido": D(70200),
    }


def test_si_solo_una_compro_el_sobrante_es_todo_de_ella(m):
    m.compro(m.uno, "MAT-CEM", 300, 190)
    m.compro(m.dos, "MAT-ARE", 5, 310)  # de otro insumo: no cuenta para el cemento

    m.inventario({"MAT-CEM": "40"}, g=m.dos)

    assert m.existencia("MAT-CEM") == (D(40), D(190))
    assert _partes("MAT-CEM") == {ETAPA_1: D(40)}
    assert _de_las_previas(m.uno) == D(57000 - 7600)
    assert _consumido(m.dos) == D(1550)  # su arena, entera


@pytest.mark.parametrize(
    ("compraron", "partes"),
    [
        ((1, 2), (D("3.3333333333"), D("6.6666666667"))),
        ((2, 1), (D("6.6666666666"), D("3.3333333334"))),  # hacia abajo, no a lo más cercano
    ],
)
def test_las_partes_suman_exacto_y_la_ultima_se_lleva_el_resto(m, compraron, partes):
    for g, bultos in zip((m.uno, m.dos), compraron, strict=True):
        m.compro(g, "MAT-CEM", bultos, 190)

    m.inventario({"MAT-CEM": "10"})

    assert _partes("MAT-CEM") == dict(zip((ETAPA_1, ETAPA_2), partes, strict=True))


def test_la_obra_que_no_compro_no_lleva_ni_el_resto(m):
    tercera, cuarta = (arboleda(obra=f"Cumbres Etapa {n}", sufijo=f"-{n}") for n in (3, 4))
    for g in (tercera, cuarta):
        comparten(g.obra, con=m.uno.obra)
    for g in (m.uno, m.dos, tercera):
        m.compro(g, "MAT-CEM", 1, 190)

    m.inventario({"MAT-CEM": "10"})

    assert _partes("MAT-CEM") == {
        ETAPA_1: D("3.3333333333"),
        ETAPA_2: D("3.3333333333"),
        "Cumbres Etapa 3": D("3.3333333334"),
    }


# --- El tope: lo que cada una compró ----------------------------------------------------------


def test_lo_que_rebasa_el_tope_de_una_se_le_descuenta_a_la_otra(m):
    m.compro(m.uno, "MAT-CEM", 300, 190)
    m.compro(m.dos, "MAT-CEM", 100, 210)

    m.inventario({"MAT-CEM": "400"})

    assert m.existencia("MAT-CEM") == (D(400), D(195))
    assert _partes("MAT-CEM") == {ETAPA_1: D(300), ETAPA_2: D(100)}
    descontado = [previas.importes(g.obra, _hoy()).descontado for g in (m.uno, m.dos)]
    assert descontado == [D(57000), D(21000)]
    assert (_de_las_previas(m.uno), _de_las_previas(m.dos)) == (0, 0)
    assert _cuadre(m) == {
        "compras previas": D(78000),
        "ajustes": 0,
        "en almacén": D(78000),
        "consumido": 0,
    }


def test_con_mas_contado_que_comprado_el_consumo_previo_queda_en_cero_y_nunca_negativo(m):
    m.compro(m.uno, "MAT-CEM", 3, 190)
    m.compro(m.dos, "MAT-CEM", 1, 210)

    m.inventario({"MAT-CEM": "8"})

    assert m.existencia("MAT-CEM") == (D(8), D(195))
    assert _partes("MAT-CEM") == {ETAPA_1: D(6), ETAPA_2: D(2)}
    assert (_de_las_previas(m.uno), _de_las_previas(m.dos)) == (0, 0)
    assert _cuadre(m)["ajustes"] == D(1560 - 780)  # lo que ninguna compró


def test_lo_que_rebasa_se_reparte_entre_las_que_tienen_lugar_en_proporcion_a_su_parte(m):
    """Tres obras: 100 a $100, 200 a $400 y 100 a $300, y se cuentan 200 a $300: 50, 100 y 50. A la
    primera le tocarían $15,000 y compró $10,000; los $5,000 van a las otras, dos a uno."""
    tercera = arboleda(obra="Cumbres Etapa 3", sufijo="-3")
    comparten(tercera.obra, con=m.uno.obra)
    m.compro(m.uno, "MAT-CEM", 100, 100)
    m.compro(m.dos, "MAT-CEM", 200, 400)
    m.compro(tercera, "MAT-CEM", 100, 300)

    m.inventario({"MAT-CEM": "200"})

    descontado = [previas.importes(g.obra, _hoy()).descontado for g in (m.uno, m.dos, tercera)]
    assert descontado[0] == D(10000)
    assert [round(d, 2) for d in descontado] == [D(10000), D("33333.33"), D("16666.67")]
    assert sum(descontado) == D(60000)


def test_lo_que_vuelve_a_rebasar_en_la_segunda_vuelta_pasa_a_la_que_aun_tiene_lugar(m):
    """100 a $100, 100 a $240 y 100 a $440: se cuentan 240 a $260, 80 y $20,800 cada una. La
    primera topa en $10,000 y sobran $10,800; la mitad de eso deja a la segunda en su tope, $24,000,
    y lo que no le cupo ($2,200) es de la tercera."""
    tercera = arboleda(obra="Cumbres Etapa 3", sufijo="-3")
    comparten(tercera.obra, con=m.uno.obra)
    for g, precio in ((m.uno, 100), (m.dos, 240), (tercera, 440)):
        m.compro(g, "MAT-CEM", 100, precio)

    m.inventario({"MAT-CEM": "240"})

    descontado = [previas.importes(g.obra, _hoy()).descontado for g in (m.uno, m.dos, tercera)]
    assert descontado == [D(10000), D(24000), D(28400)]


def test_el_tope_de_la_otra_es_lo_que_habia_comprado_a_la_fecha_del_reporte(m, time_machine):
    """300 a $190 y 100 a $170, y el 1 de septiembre se cuentan los 400, a $185: a Etapa 2 le tocan
    $18,500 y compró $17,000, así que $1,500 son de Etapa 1. El 10 compra otros 10: ya le caben."""
    el_1, el_10 = datetime.date(2026, 9, 1), datetime.date(2026, 9, 10)
    time_machine.move_to(datetime.datetime(2026, 9, 1, 18, tzinfo=datetime.UTC), tick=False)
    m.compro(m.uno, "MAT-CEM", 300, 190)
    m.compro(m.dos, "MAT-CEM", 100, 170)
    m.inventario({"MAT-CEM": "400"})

    m.compro(m.dos, "MAT-CEM", 10, 170, fecha=el_10)

    def descontado(al) -> list[D]:
        return [previas.importes(g.obra, al).descontado for g in (m.uno, m.dos)]

    assert descontado(el_1) == [D(57000), D(17000)]
    assert descontado(el_10) == [D(55500), D(18500)]


def test_con_importes_de_millones_lo_descontado_suma_exacto_lo_que_sobro(m):
    """Tres obras: 200,000 a $100, 400,000 a $200 y 600,000 a $300, y se cuentan 800,000 a
    $233.3333333333, $186,666,666.66664. La primera topa en $20,000,000 y lo que rebasa va a las
    otras con 20 decimales, que con los 28 dígitos de siempre no caben."""
    tercera = arboleda(obra="Cumbres Etapa 3", sufijo="-3")
    comparten(tercera.obra, con=m.uno.obra)
    m.compro(m.uno, "MAT-CEM", 200_000, 100)
    m.compro(m.dos, "MAT-CEM", 400_000, 200)
    m.compro(tercera, "MAT-CEM", 600_000, 300)

    m.inventario({"MAT-CEM": "800000"})

    descontado = [previas.importes(g.obra, _hoy()).descontado for g in (m.uno, m.dos, tercera)]
    assert descontado[0] == D(20_000_000)
    with localcontext(prec=80):
        assert sum(descontado) == D("186666666.66664")


def test_repartir_redondea_hacia_abajo_y_suma_exacto_con_mas_digitos_de_los_de_siempre():
    partes = reparto.repartir(D(200_000_000), dict.fromkeys((1, 2, 3), D(1)), decimales=20)

    una = D("66666666.66666666666666666666")
    assert partes == {1: una, 2: una, 3: D("66666666.66666666666666666668")}


def test_lo_descontado_de_mas_tambien_se_reparte_entre_las_compras_de_la_obra(m):
    m.compro(m.uno, "MAT-CEM", 300, 190)
    m.compro(m.dos, "MAT-CEM", 60, 210, m.dos.muros(1))
    m.compro(m.dos, "MAT-CEM", 40, 210)

    m.inventario({"MAT-CEM": "400"})

    de_etapa_2 = previas.importes(m.dos.obra, _hoy())
    assert (de_etapa_2.con_partida, de_etapa_2.sin_partida) == (0, 0)


# --- Sin compras previas ----------------------------------------------------------------------


def test_sin_compras_previas_entra_al_costo_de_opus_y_no_se_le_descuenta_a_nadie(m):
    for g in (m.uno, m.dos):
        m.insumo(g, "MAT-CAL", "bulto", "90")
    m.compro(m.uno, "MAT-CEM", 300, 190)

    m.inventario({"MAT-CAL": "5"})

    assert m.existencia("MAT-CAL") == (D(5), D(90))
    assert _partes("MAT-CAL") == {}
    assert (_consumido(m.uno), _consumido(m.dos)) == (D(57000), 0)
    assert _cuadre(m)["ajustes"] == D(450)


def test_lo_que_se_compro_antes_y_se_captura_despues_ya_no_mueve_lo_que_no_era_de_nadie(m):
    m.inventario({"MAT-CEM": "5"})

    m.compro(m.dos, "MAT-CEM", 100, 210)

    assert _partes("MAT-CEM") == {}
    assert _de_las_previas(m.dos) == D(21000)


# --- El faltante, según lo que cada una recibió -----------------------------------------------


def test_el_faltante_es_de_cada_obra_segun_lo_que_recibio_menos_lo_devuelto(m):
    m.recibe(m.uno, "MAT-ARE", 14)
    m.devuelve(m.uno, "MAT-ARE", 2)
    m.recibe(m.dos, "MAT-ARE", 4)

    m.inventario({"MAT-ARE": "8"})

    assert (_del_faltante(m.uno), _del_faltante(m.dos)) == (D(1800), D(600))
    assert m.existencia("MAT-ARE") == (D(8), D(300))
    por_dia = libro.consumo_por_dia(m.uno.obra, al=_hoy())
    assert (por_dia.con_partida, por_dia.faltante_inicial) == ({}, D(1800))
    assert _cuadre(m)["ajustes"] == 0


def test_si_solo_una_recibio_el_faltante_es_suyo(m):
    m.recibe(m.dos, "MAT-ARE", 4)

    m.inventario({"MAT-ARE": "3"})

    assert (_del_faltante(m.uno), _del_faltante(m.dos)) == (0, D(300))


def test_lo_que_llego_por_traspaso_y_falta_se_reparte_en_partes_iguales(m):
    fresnos = arboleda(obra="Los Fresnos", sufijo="-f")
    asignar(m.tomas, "almacenista", fresnos.obra)
    malla = m.insumo(fresnos, "MAT-MAL", "m2", "50")
    for g in (m.uno, m.dos):
        m.insumo(g, "MAT-MAL", "m2", "50")
    m.recibe(fresnos, "MAT-MAL", 10, costo="50")
    traspaso = traspasos.enviar(
        m.tomas, fresnos.obra, m.dos.obra, [traspasos.PorEnviar(malla, D(10))]
    )
    traspasos.recibir(m.tomas, traspaso, {r: D(10) for r in traspaso.renglones.all()})
    assert m.existencia("MAT-MAL") == (D(10), D(50))

    m.inventario({"MAT-MAL": "6"})

    assert (_del_faltante(m.uno), _del_faltante(m.dos)) == (D(100), D(100))


def test_lo_que_salio_a_las_partidas_y_volvio_no_cuenta_como_recibido(m):
    """Etapa 1 recibió 6 y Etapa 2, 2; Etapa 1 sacó 4 a sus muros y regresó 1. Faltan 2 de 5: tres
    partes a una. Contadas la salida y su devolución serían 3 a 2."""
    m.recibe(m.uno, "MAT-ARE", 6)
    m.recibe(m.dos, "MAT-ARE", 2)
    salida = salidas.registrar(
        m.tomas, m.uno.insumo("MAT-ARE"), m.uno.muros(1), D(4), recibe=m.tomas
    )
    salidas.devolver(m.tomas, salida, D(1))

    m.inventario({"MAT-ARE": "3"})

    assert _partes("MAT-ARE") == {ETAPA_1: D("1.5"), ETAPA_2: D("0.5")}


def test_con_recepciones_de_verdad_cuenta_lo_que_llego_al_almacen_y_no_lo_directo_al_frente(
    m, archivos_en_memoria
):
    """Etapa 1 recibe 20 bulto y devuelve 8 al proveedor; Etapa 2 recibe 4 y, en otro pedido, 30
    directo al frente. Faltan 8 de 16: 6 y 2."""
    robledo = constructora_robledo()

    def llega(g, bultos, *, directo=False):
        pedido = pedido_de_cemento(g, robledo, bultos)
        if pedido.estado == EstadoDePedido.POR_AUTORIZAR:
            pedidos.autorizar(g.direccion, pedido)
            pedido.refresh_from_db()
        al_frente = pedido.renglones.all() if directo else ()
        return recibido_entero(
            m.tomas, pedido, archivos_en_memoria, FOTO, directo_al_frente=al_frente
        )

    recepcion = llega(m.uno, "20")
    devoluciones.devolver(
        m.tomas, recepcion, {recepcion.renglones.get(): D(8)}, motivo="Llegó húmedo"
    )
    llega(m.dos, "4")
    llega(m.dos, "30", directo=True)
    assert m.existencia("MAT-CEM")[0] == 16

    m.inventario({"MAT-CEM": "8"})

    assert _partes("MAT-CEM") == {ETAPA_1: D(6), ETAPA_2: D(2)}
    assert _cuadre(m)["ajustes"] == 0


def test_la_que_devolvio_mas_de_lo_que_recibio_no_lleva_faltante(m):
    m.recibe(m.uno, "MAT-ARE", 5)
    m.devuelve(m.dos, "MAT-ARE", 1)

    m.inventario({"MAT-ARE": "2"})

    assert _partes("MAT-ARE") == {ETAPA_1: D(2)}


# --- Nada se reparte hasta que se autoriza ----------------------------------------------------


def _como_van(m) -> tuple:
    return (
        libro.existencias(m.uno.obra),
        _consumido(m.uno),
        _consumido(m.dos),
        ParteDelInventarioInicial.objects.count(),
    )


def test_enviado_y_rechazado_no_cambia_nada_y_se_puede_abrir_otro(m):
    m.compro(m.uno, "MAT-CEM", 300, 190)
    m.recibe(m.dos, "MAT-ARE", 4)
    antes = _como_van(m)
    assert antes[1:] == (D(57000), 0, 0)

    conteo = m.cuenta({"MAT-CEM": "40", "MAT-ARE": "3"})

    assert conteo.estado == EstadoDeConteo.POR_AUTORIZAR
    assert _como_van(m) == antes
    conteos.rechazar(direccion_de(m.uno.obra), conteo, "Mal contado")
    assert _como_van(m) == antes
    m.inventario({"MAT-CEM": "40", "MAT-ARE": "3"}, g=m.dos)  # control: el siguiente sí
    assert _como_van(m)[1:] == (D(57000 - 7600), D(300), 2)


def test_otra_compra_previa_capturada_despues_no_cambia_las_partes(m):
    m.compro(m.uno, "MAT-CEM", 300, 190)
    m.compro(m.dos, "MAT-CEM", 100, 210)
    m.inventario({"MAT-CEM": "40"})

    m.compro(m.dos, "MAT-CEM", 100, 210)

    assert _partes("MAT-CEM") == {ETAPA_1: D(30), ETAPA_2: D(10)}
    assert (_de_las_previas(m.uno), _de_las_previas(m.dos)) == (D("51150"), D("40050"))


def test_al_capturarlo_dice_entre_que_obras_se_reparte(client, m):
    conteo = conteos.crear_inventario_inicial(m.tomas, m.uno.obra)
    client.force_login(m.tomas)

    pagina = client.get(reverse("almacen:conteo", args=[conteo.pk])).text

    dice = texto(elemento(pagina, "[data-instrucciones-del-conteo]"))
    assert f"las diferencias se reparten entre {ETAPA_1} y {ETAPA_2}:" in dice


# --- Uno más, por una obra que llegó después --------------------------------------------------


@pytest.fixture
def llega_etapa_2():
    """Etapa 1 ya hizo el suyo; Etapa 2 aún no se conecta. En el almacén hay 20 bulto a $195.00,
    8 m3 de arena a $300.00 y 5 m2 de malla a $50.00."""
    m = Cumbres(conectadas=False)
    for g in (m.uno, m.dos):
        m.insumo(g, "MAT-MAL", "m2", "70")
    m.compro(m.uno, "MAT-CEM", 300, 190)
    m.recibe(m.uno, "MAT-CEM", 20, costo="195")
    m.recibe(m.uno, "MAT-ARE", 8)
    m.recibe(m.uno, "MAT-MAL", 5, costo="50")
    m.inventario({"MAT-CEM": "20", "MAT-ARE": "8", "MAT-MAL": "5"})
    return m


def _existencias(client, quien, g) -> str:
    client.force_login(quien)
    return client.get(reverse("almacen:existencias", args=[g.obra.pk])).text


def _en_el_conteo(client, quien, conteo) -> dict[str, str]:
    """Lo que la pantalla del conteo dice de cada insumo, por su clave."""
    client.force_login(quien)
    pagina = client.get(reverse("almacen:conteo", args=[conteo.pk])).text
    return {
        r.insumo.clave: texto(elemento(pagina, f"#insumo-{r.insumo_id}"))
        for r in conteo.renglones.select_related("insumo")
    }


def test_existencias_pregunta_por_todas_las_obras_del_almacen_y_no_solo_por_esta(client, m):
    fresnos = arboleda(obra="Los Fresnos", sufijo="-f")
    asignar(m.tomas, "almacenista", fresnos.obra)

    def pregunta(g) -> str:
        return texto(elemento(_existencias(client, m.tomas, g), "[data-abrir-inventario]"))

    for g in (m.uno, m.dos):
        assert "¿Alguna de las obras que surte ya estaba en curso en su fecha" in pregunta(g)
    assert "¿La obra ya estaba en curso en su fecha de corte?" in pregunta(fresnos)


def test_la_liga_al_inventario_inicial_abre_por_la_obra_desde_la_que_se_entro(client, m):
    """Tomás edita el almacén en las dos y el conteo se abrió desde Etapa 2."""
    m.inventario({"MAT-CEM": "5"}, g=m.dos)

    for g in (m.uno, m.dos):
        hecho = elemento(_existencias(client, m.tomas, g), "[data-inventario-hecho]")
        (liga,) = re.findall(r'href="([^"]*)"', hecho)
        assert client.get(liga).context["obra"] == g.obra


def test_existencias_nombra_a_todas_las_que_llegaron(client, llega_etapa_2):
    m = llega_etapa_2
    # De alta después de Etapa 2; por nombre, antes.
    club = arboleda(obra="Cumbres Casa Club", sufijo="-club")
    for g in (m.dos, club):
        m.compro(g, "MAT-CEM", 50, 210)
    m.conecta_etapa_2()
    comparten(club.obra, con=m.uno.obra)

    ofrece = texto(elemento(_existencias(client, m.tomas, m.uno), "[data-abrir-inventario]"))

    assert f"Cumbres Casa Club y {ETAPA_2} llegaron al almacén con compras previas" in ofrece


def test_existencias_ofrece_otro_por_la_obra_con_compras_previas_y_ya_hecho_no(
    client, llega_etapa_2
):
    m = llega_etapa_2
    m.compro(m.dos, "MAT-CEM", 50, 210)
    assert "data-abrir-inventario" not in _existencias(client, m.tomas, m.uno)

    m.conecta_etapa_2()

    for g in (m.uno, m.dos):
        ofrece = texto(elemento(_existencias(client, m.tomas, g), "[data-abrir-inventario]"))
        assert "Hacer otro inventario inicial" in ofrece
        assert f"{ETAPA_2} llegó al almacén con compras previas" in ofrece
    # A quien no lo captura no se le ofrece, y nadie lo está capturando todavía.
    sin_ofrecer = _existencias(client, m.dos.compras, m.dos)
    assert "data-abrir-inventario" not in sin_ofrecer and SE_CAPTURA not in sin_ofrecer

    client.force_login(m.tomas)
    abierto = client.post(reverse("almacen:inventario_inicial", args=[m.dos.obra.pk]))
    conteo = conteos.inventario_inicial(m.uno.obra)
    assert abierto.url == reverse("almacen:conteo", args=[conteo.pk])
    captura = client.get(abierto.url).text
    dice = texto(elemento(captura, "[data-instrucciones-del-conteo]"))
    assert f"El almacén ya hizo un inventario inicial: este es por {ETAPA_2}." in dice
    sigue = elemento(_existencias(client, m.tomas, m.uno), "[data-abrir-inventario]")
    assert "Seguir el inventario inicial" in sigue
    en_que_va = elemento(_existencias(client, m.dos.compras, m.dos), "[data-inventario-inicial]")
    assert SE_CAPTURA in en_que_va

    for renglon in conteo.renglones.all():
        conteos.contar(m.tomas, renglon, libro.existencia(renglon.insumo))
    hacer_inventario_inicial(m.tomas, conteo)

    pagina = _existencias(client, m.tomas, m.dos)
    assert "data-abrir-inventario" not in pagina and "data-inventario-hecho" in pagina
    with pytest.raises(conteos.ConteoRechazado, match="El almacén Cumbres ya tiene su inventario"):
        conteos.crear_inventario_inicial(m.tomas, m.dos.obra)


def test_la_que_llega_sin_compras_previas_no_pide_otro(client, llega_etapa_2):
    m = llega_etapa_2
    m.conecta_etapa_2()

    assert "data-abrir-inventario" not in _existencias(client, m.tomas, m.dos)
    client.force_login(m.tomas)
    client.post(reverse("almacen:inventario_inicial", args=[m.dos.obra.pk]))
    assert Conteo.objects.filter(inicial=True).count() == 1

    m.compro(m.dos, "MAT-ARE", 2, 310)  # control: se le capturan
    assert "data-abrir-inventario" in _existencias(client, m.tomas, m.dos)


def test_en_el_segundo_lo_que_sobra_es_de_la_que_llego_y_lo_demas_no_es_de_nadie(
    client, llega_etapa_2
):
    m = llega_etapa_2
    m.compro(m.dos, "MAT-CEM", 50, 210)
    m.conecta_etapa_2()
    de_etapa_1 = _consumido(m.uno)

    conteo = m.cuenta({"MAT-CEM": "26", "MAT-ARE": "7", "MAT-MAL": "6"}, g=m.dos)
    dice = _en_el_conteo(client, m.dos.direccion, conteo)
    conteos.autorizar(direccion_de(m.dos.obra), conteo)

    (entrada,) = libro.del_origen(conteo.ajustes.get(insumo__clave="MAT-CEM"))
    assert (entrada.cantidad, entrada.costo_unitario) == (D(6), D(210))
    assert _partes("MAT-CEM") == {ETAPA_2: D(6)}
    assert (_consumido(m.dos), _consumido(m.uno)) == (D(9240), de_etapa_1)
    (faltante,) = libro.del_origen(conteo.ajustes.get(insumo__clave="MAT-ARE"))
    assert (faltante.sentido, faltante.cantidad) == ("salida", D(1))
    (malla,) = libro.del_origen(conteo.ajustes.get(insumo__clave="MAT-MAL"))
    assert (malla.sentido, malla.cantidad, malla.costo_unitario) == ("entrada", D(1), D(50))
    assert (_partes("MAT-ARE"), _partes("MAT-MAL")) == ({}, {})
    assert _cuadre(m)["ajustes"] == D(50 - 300)

    # La pantalla los nombra como lo que son, y valúa cada uno a lo que se movió.
    assert "Sobrante 6 bulto" in dice["MAT-CEM"] and "$1,260.00" in dice["MAT-CEM"]
    assert "En menos 1 m3" in dice["MAT-ARE"] and "$300.00" in dice["MAT-ARE"]
    assert "En más 1 m2" in dice["MAT-MAL"] and "$50.00" in dice["MAT-MAL"]


def test_en_el_segundo_el_faltante_de_lo_que_ella_compro_tampoco_es_de_nadie(client, llega_etapa_2):
    m = llega_etapa_2
    m.compro(m.dos, "MAT-ARE", 10, 310)
    m.conecta_etapa_2()

    conteo = m.inventario({"MAT-CEM": "20", "MAT-ARE": "7", "MAT-MAL": "5"}, g=m.dos)

    assert "En menos 1 m3" in _en_el_conteo(client, m.dos.direccion, conteo)["MAT-ARE"]
    assert _partes("MAT-ARE") == {}
    assert (_del_faltante(m.uno), _del_faltante(m.dos)) == (0, 0)
    assert _consumido(m.dos) == D(3100)


def test_el_segundo_ya_autorizado_dice_lo_mismo_cuando_llega_otra_con_compras_previas(
    client, llega_etapa_2
):
    m = llega_etapa_2
    m.compro(m.dos, "MAT-CEM", 50, 210)
    m.conecta_etapa_2()
    conteo = m.inventario({"MAT-CEM": "26", "MAT-ARE": "9", "MAT-MAL": "5"}, g=m.dos)

    tercera = arboleda(obra="Cumbres Etapa 3", sufijo="-3")
    m.compro(tercera, "MAT-ARE", 10, 310)
    comparten(tercera.obra, con=m.uno.obra)

    dice = _en_el_conteo(client, m.dos.direccion, conteo)
    assert "Sobrante 6 bulto" in dice["MAT-CEM"]
    assert "En más 1 m3" in dice["MAT-ARE"]  # Etapa 3, que sí la compró, no entró en este


def test_la_que_entro_en_un_inventario_inicial_ya_no_cambia_de_almacen(m):
    """Sin una compra ni un movimiento, Etapa 2 entró en el que se abrió desde Etapa 1."""
    m.inventario({"MAT-CEM": "5"})

    assert almacenes.con_historia([m.dos.obra]) == {m.dos.obra.pk}
    with pytest.raises(conexiones.ConexionRechazada, match="no puede cambiar de almacén"):
        conexiones.separar(m.ines, m.dos.obra)


# --- El de una sola obra ----------------------------------------------------------------------


def test_en_un_almacen_de_una_sola_obra_es_el_de_hoy_y_no_se_ofrece_otro(client, m):
    fresnos = arboleda(obra="Los Fresnos", sufijo="-f")
    asignar(m.tomas, "almacenista", fresnos.obra)
    m.compro(fresnos, "MAT-ARE", 40, 375)

    m.inventario({"MAT-ARE": "8"}, g=fresnos)

    assert _de_las_previas(fresnos) == D(12000)
    assert libro.costo_promedio(fresnos.insumo("MAT-ARE")) == D(375)
    m.compro(fresnos, "MAT-CEM", 5, 210)
    pagina = _existencias(client, m.tomas, fresnos)
    assert "data-abrir-inventario" not in pagina and "data-inventario-hecho" in pagina
    with pytest.raises(conteos.ConteoRechazado, match="La obra ya tiene su inventario inicial"):
        conteos.crear_inventario_inicial(m.tomas, fresnos.obra)


# --- A la vez ---------------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_abrir_otro_mientras_se_autoriza_el_primero_se_rechaza(monkeypatch):
    m = Cumbres()
    conteo = m.cuenta({"MAT-CEM": "5"})
    direccion = direccion_de(m.uno.obra)
    detenida = hilos.detener(monkeypatch, avisos, "avisar_en")
    autoriza, abre = hilos.la_segunda_espera(
        detenida,
        lambda: conteos.autorizar(direccion, Conteo.objects.get(pk=conteo.pk)),
        lambda: conteos.crear_inventario_inicial(m.tomas, m.dos.obra),
    )
    autoriza.resultado()

    with pytest.raises(conteos.ConteoRechazado, match="ya tiene su inventario inicial"):
        abre.resultado()
    assert Conteo.objects.get().estado == EstadoDeConteo.AUTORIZADO
