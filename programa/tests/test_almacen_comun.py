"""La requisición propuesta y el programa de suministros de una obra que comparte almacén (spec
#210, ticket #219): la existencia del almacén común se enseña y no se resta. El almacén «Cumbres»
surte a Cumbres Etapa 1 y a Cumbres Etapa 2; el de Los Fresnos, solo a ella (el control: ahí todo
es como siempre). El programa de la semana del 26/10/2026 pide en cada obra 80 bulto de cemento
gris (MAT-CEM), 0.8 m3 de arena (MAT-ARE) y 2 hora de revolvedora (EQ-REV), todo para los «Muros»
del Edificio 1. Hoy es el martes 20/10/2026 (`conftest`)."""

from decimal import Decimal as D

import pytest
from django.db import transaction
from django.urls import reverse

from almacen import almacenes, libro, unidades
from almacen.models import Almacen
from compras import cotizaciones, empresas, pedidos, proveedores, requisiciones
from compras import propuestas as de_compras
from compras.cotizaciones import Precio
from compras.models import Requisicion
from compras.tests.utiles import MOTIVO_DE_AUTORIZACION, arboleda, requisitar
from obras.tests.utiles import crear_administrador
from presupuesto.models import InsumoPorUnidad
from programa import propuestas, semanas
from programa.tests.utiles import programar, semana
from tests import hilos
from tests.elementos import elemento, elementos, mensajes, texto

pytestmark = pytest.mark.django_db

NOTA = "[data-existencia-sin-restar]"
NOTA_DE_SUMINISTROS = "[data-almacen-comun]"


def _obra(nombre: str, sufijo: str):
    """La obra sintética con 2 bulto de cemento por m2 de muro (40 m2 en cada lote: 80 bulto) y
    los «Muros» del Edificio 1 programados al 100 % en la semana 1."""
    g = arboleda(obra=nombre, sufijo=sufijo)
    InsumoPorUnidad.objects.filter(
        insumo__obra=g.obra, insumo__clave="MAT-CEM", cantidad=D("0.1")
    ).update(cantidad=D("2"))
    programar(g.residente, g.obra, g.muros(1), 1, 100)
    return g


def _surte_tambien_a(obra, otra) -> None:
    """Desde ahora el almacén de `obra` surte también a `otra`, que aún no mueve material."""
    admin = crear_administrador(f"admin-de-{otra.pk}")
    assert almacenes.conectar(admin, otra, almacenes.de(obra))


@pytest.fixture
def etapa_1():
    g = _obra("Cumbres Etapa 1", "-1")
    Almacen.objects.filter(ligas__obra=g.obra).update(nombre="Cumbres")
    return g


@pytest.fixture
def etapa_2(etapa_1):
    g = _obra("Cumbres Etapa 2", "-2")
    _surte_tambien_a(etapa_1.obra, g.obra)
    return g


@pytest.fixture
def fresnos():
    return _obra("Los Fresnos", "-f")


def _entran(g, cantidad: str, clave: str = "MAT-CEM") -> None:
    libro.registrar_entrada(
        g.insumo(clave),
        unidades.Cantidad(D(cantidad)),
        costo_unitario=D("1"),
        origen=g.obra,
        quien=g.compras,
    )


def _salen(g, cantidad: str) -> None:
    libro.registrar_salida(
        g.insumo("MAT-CEM"), unidades.Cantidad(D(cantidad)), origen=g.obra, quien=g.compras
    )


def _pedidos_sin_recibir(g, **por_clave: str) -> None:
    """Requisita y pide `por_clave` (`MAT_CEM="10"`) con cargo a la Cimentación, que el programa
    no trae: el saldo por requisitar de los Muros queda entero."""
    cantidades = {clave.replace("_", "-"): D(c) for clave, c in por_clave.items()}
    requisitar(g, *((g.cimentacion(1), clave, c) for clave, c in cantidades.items()))
    proveedor = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    empresa = empresas.dar_de_alta(
        crear_administrador(f"admin-{g.obra.pk}"),
        f"Constructora {g.obra.pk}",
        clave=f"C{g.obra.pk}",
        rfc="CAA010101AB1",
    )
    precios = [Precio(g.insumo(clave), D("1")) for clave in cantidades]
    cotizaciones.capturar(g.compras, g.obra, proveedor, precios)
    pedidos.crear(
        g.compras,
        g.obra,
        proveedor,
        empresa,
        pedidos.propuesta(g.obra, proveedor),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )


def _generar(g, **como) -> Requisicion:
    return propuestas.generar(g.obra, semanas.visibles(g.obra)[1], **como)


def _propone(propuesta) -> dict[str, D]:
    """{clave: cantidad} de sus renglones: uno por insumo, todos de los Muros del Edificio 1."""
    return {r.insumo.clave: r.cantidad for r in propuesta.renglones.select_related("insumo")}


LO_DEMAS = {"MAT-ARE": D("0.8"), "EQ-REV": D("2")}


# La cuenta.


def test_en_un_almacen_comun_la_existencia_no_se_resta(etapa_1, etapa_2):
    _entran(etapa_1, "50")
    _pedidos_sin_recibir(etapa_1, MAT_CEM="10")

    assert _propone(_generar(etapa_1)) == {"MAT-CEM": D("70"), **LO_DEMAS}
    # Lo que Etapa 1 tiene pedido no le resta a Etapa 2.
    assert _propone(_generar(etapa_2)) == {"MAT-CEM": D("80"), **LO_DEMAS}


def test_en_una_obra_que_no_comparte_la_existencia_se_resta(etapa_2, fresnos):
    # Hay otro almacén, que sí es común: no le cambia nada a Los Fresnos.
    _entran(fresnos, "50")
    _pedidos_sin_recibir(fresnos, MAT_CEM="10")

    assert _propone(_generar(fresnos)) == {"MAT-CEM": D("20"), **LO_DEMAS}


def test_se_sigue_proponiendo_aunque_haya_de_sobra(etapa_1, etapa_2, fresnos):
    _entran(etapa_1, "500")
    _entran(fresnos, "500")

    assert _propone(_generar(etapa_2)) == {"MAT-CEM": D("80"), **LO_DEMAS}
    assert _propone(_generar(fresnos)) == LO_DEMAS  # sin cemento


@pytest.mark.parametrize(
    ("pedidos_sin_recibir", "cemento"), [("80", {}), ("79", {"MAT-CEM": D("1")})]
)
def test_lo_pedido_sin_recibir_de_la_obra_si_se_resta(
    etapa_1, etapa_2, pedidos_sin_recibir, cemento
):
    _entran(etapa_2, "50")
    _pedidos_sin_recibir(etapa_1, MAT_CEM=pedidos_sin_recibir)

    assert _propone(_generar(etapa_1)) == {**cemento, **LO_DEMAS}


def test_si_no_queda_nada_que_proponer_no_dice_que_la_existencia_lo_cubra(
    client, etapa_1, etapa_2, fresnos
):
    _pedidos_sin_recibir(etapa_1, MAT_CEM="80", MAT_ARE="0.8", EQ_REV="2")
    for clave, cantidad in (("MAT-CEM", "80"), ("MAT-ARE", "0.8"), ("EQ-REV", "2")):
        _entran(fresnos, cantidad, clave)

    def lo_que_dice(g) -> list[str]:
        client.force_login(g.residente)
        respuesta = client.post(
            reverse("programa:generar_propuesta", args=[g.obra.pk]),
            {"semana": semana(1).isoformat()},
            follow=True,
        )
        return mensajes(respuesta.text)

    assert lo_que_dice(etapa_1) == [
        "La semana del 26/10/2026 no deja nada que requisitar: el programa no pide insumos o lo "
        "pedido sin recibir ya lo cubre."
    ]
    assert lo_que_dice(fresnos) == [
        "La semana del 26/10/2026 no deja nada que requisitar: el programa no pide insumos o la "
        "existencia y lo pedido sin recibir ya lo cubren."
    ]
    assert not Requisicion.objects.filter(semana__isnull=False).exists()


# La nota de la requisición propuesta.


def _pagina(client, g, requisicion, clave: str = "MAT-CEM", **parametros) -> str:
    client.force_login(g.residente)
    return client.get(
        reverse("compras:requisicion", args=[requisicion.pk]),
        {"insumo": g.insumo(clave).pk, **parametros},
    ).text


def _nota(html: str) -> str:
    """La nota del insumo elegido, dentro de su detalle."""
    return texto(elemento(elemento(html, "[data-detalle]"), NOTA))


def _sin_nota(html: str) -> bool:
    """La página abrió en el cemento, con su detalle, y no trae la nota ni su texto."""
    assert "Cemento gris" in elemento(html, "[data-insumo-elegido]")
    return not elementos(html, NOTA) and "no se restaron" not in html and "común" not in html


def test_la_propuesta_dice_lo_que_hay_hoy_y_que_no_se_resto(client, etapa_1, etapa_2):
    _entran(etapa_1, "50")  # Etapa 2 nunca ha movido cemento
    propuesta = _generar(etapa_2)

    html = _pagina(client, etapa_2, propuesta)
    assert _nota(html) == "Hay 50 bulto en el almacén común: no se restaron."

    _salen(etapa_1, "20")

    html = _pagina(client, etapa_2, propuesta)
    assert _nota(html) == "Hay 30 bulto en el almacén común: no se restaron."
    assert "80 bulto" in elemento(html, "[data-lotes]")
    assert _propone(propuesta) == {"MAT-CEM": D("80"), **LO_DEMAS}


def test_cada_insumo_dice_lo_suyo_y_sin_existencia_lo_dice(client, etapa_1, etapa_2):
    _entran(etapa_1, "50")
    _entran(etapa_1, "7.5", "MAT-ARE")
    propuesta = _generar(etapa_2)

    def nota(clave: str) -> str:
        return _nota(_pagina(client, etapa_2, propuesta, clave))

    assert nota("MAT-CEM") == "Hay 50 bulto en el almacén común: no se restaron."
    assert nota("MAT-ARE") == "Hay 7.5 m3 en el almacén común: no se restaron."
    assert nota("EQ-REV") == "Hoy no hay existencia en el almacén común. La propuesta no la resta."


def test_con_1_bulto_lo_dice_en_singular(client, etapa_1, etapa_2):
    _entran(etapa_1, "1")

    assert _nota(_pagina(client, etapa_2, _generar(etapa_2))) == (
        "Hay 1 bulto en el almacén común: no se restó."
    )


def test_una_existencia_que_se_lee_como_cero_dice_que_no_hay(client, etapa_1, etapa_2):
    # Un resto de convertir unidades, menor que los decimales de la pantalla, se leería «Hay 0».
    _entran(etapa_1, "0.00004")
    _entran(etapa_1, "0.0001", "MAT-ARE")
    assert libro.existencia(etapa_2.insumo("MAT-CEM")) == D("0.00004")
    propuesta = _generar(etapa_2)

    assert _nota(_pagina(client, etapa_2, propuesta)) == (
        "Hoy no hay existencia en el almacén común. La propuesta no la resta."
    )
    # Control: lo menos que la pantalla alcanza a decir.
    assert _nota(_pagina(client, etapa_2, propuesta, "MAT-ARE")) == (
        "Hay 0.0001 m3 en el almacén común: no se restaron."
    )


def test_la_nota_sale_en_todas_las_vistas_de_la_propuesta(client, etapa_1, etapa_2):
    _entran(etapa_1, "50")
    propuesta = _generar(etapa_2)
    renglon = propuesta.renglones.get(insumo__clave="MAT-CEM")
    esperada = "Hay 50 bulto en el almacén común: no se restaron."

    for parametros in (
        {},
        {"vista": "agrupador"},
        {"lote": renglon.lote_id},
        {"lote": renglon.lote_id, "vista": "agrupador"},
        {"editar": "1"},
        {"editar": "1", "lote": renglon.lote_id},
    ):
        html = _pagina(client, etapa_2, propuesta, **parametros)
        assert bool(elementos(html, "[data-edicion]")) == ("editar" in parametros)
        assert _nota(html) == esperada, parametros
    # Tras un envío que no se guardó, que pinta la edición de nuevo.
    direccion = reverse("compras:requisicion", args=[propuesta.pk])
    editando = f"{direccion}?insumo={renglon.insumo_id}&editar=1"
    pagina = client.get(editando).text
    campo = f"cantidad-{renglon.pk}"
    assert f'name="{campo}"' in pagina
    html = client.post(editando, {campo: "ochenta"}).text
    assert 'value="ochenta"' in elemento(html, "[data-edicion]")
    assert _nota(html) == esperada


def test_la_nota_va_en_unidad_de_opus_aunque_el_renglon_este_en_otra(client, etapa_1, etapa_2):
    _entran(etapa_1, "50")
    propuesta = _generar(etapa_2)
    cemento = etapa_2.insumo("MAT-CEM")
    tonelada = unidades.definir(etapa_2.compras, cemento, "tonelada", D("20"))
    renglon = propuesta.renglones.get(insumo=cemento)
    requisiciones.editar_cantidades(
        etapa_2.residente, propuesta, cemento, {renglon.pk: D("4")}, unidad=tonelada
    )

    html = _pagina(client, etapa_2, propuesta)

    assert "4 tonelada" in elemento(html, "[data-lotes]")
    assert _nota(html) == "Hay 50 bulto en el almacén común: no se restaron."


def test_la_propuesta_de_una_obra_que_no_comparte_no_trae_la_nota(client, etapa_2, fresnos):
    _entran(etapa_2, "50")
    _entran(fresnos, "50")

    assert _sin_nota(_pagina(client, fresnos, _generar(fresnos)))
    # Control: la misma pantalla de la que sí comparte.
    assert "Hay 50 bulto" in _nota(_pagina(client, etapa_2, _generar(etapa_2)))


def test_ni_enviada_ni_la_que_no_es_propuesta_traen_la_nota(client, etapa_1, etapa_2):
    _entran(etapa_1, "50")
    borrador = requisiciones.crear(etapa_2.residente, etapa_2.obra)
    requisiciones.agregar(
        borrador, [etapa_2.cimentacion(1)], etapa_2.insumo("MAT-CEM"), D("3"), motivo="Prueba"
    )
    propuesta = _generar(etapa_2)
    assert "Hay 50 bulto" in _nota(_pagina(client, etapa_2, propuesta))  # control: sin enviar

    assert _sin_nota(_pagina(client, etapa_2, borrador))
    requisiciones.enviar(etapa_2.residente, propuesta)
    assert _sin_nota(_pagina(client, etapa_2, propuesta))


# Conectar o separar después de generar.


def test_conectar_una_obra_no_toca_la_propuesta_ya_generada(client, etapa_1):
    _entran(etapa_1, "50")
    _pedidos_sin_recibir(etapa_1, MAT_CEM="10")
    propuesta = _generar(etapa_1)
    assert _propone(propuesta) == {"MAT-CEM": D("20"), **LO_DEMAS}

    _surte_tambien_a(etapa_1.obra, _obra("Cumbres Etapa 2", "-2").obra)

    html = _pagina(client, etapa_1, propuesta)
    assert "20 bulto" in elemento(html, "[data-lotes]")
    assert _propone(propuesta) == {"MAT-CEM": D("20"), **LO_DEMAS}
    assert de_compras.revision(propuesta).cambio is False
    assert not elementos(html, "[data-aviso-del-programa]")
    assert _sin_nota(html)  # en esa sí se restó

    nueva = _generar(etapa_1, reemplazar=True)

    assert _propone(nueva) == {"MAT-CEM": D("70"), **LO_DEMAS}
    html = _pagina(client, etapa_1, nueva)
    assert _nota(html) == "Hay 50 bulto en el almacén común: no se restaron."


def test_la_propuesta_de_la_obra_que_se_separa_sigue_diciendo_la_verdad(client, etapa_1, etapa_2):
    _entran(etapa_1, "50")
    propuesta = _generar(etapa_2)

    comun = almacenes.de(etapa_2.obra)
    assert almacenes.separar(crear_administrador("ines"), etapa_2.obra, comun)

    # Su almacén ya no es común, y es otro; la existencia sigue sin haberse restado.
    assert _nota(_pagina(client, etapa_2, propuesta)) == (
        "Hoy no hay existencia en el almacén de la obra. La propuesta no la resta."
    )
    _entran(etapa_2, "15")
    assert _nota(_pagina(client, etapa_2, propuesta)) == (
        "Hay 15 bulto en el almacén de la obra: no se restaron."
    )
    assert _propone(propuesta)["MAT-CEM"] == D("80")
    # Al generarla de nuevo ya se resta, y la nota se va.
    nueva = _generar(etapa_2, reemplazar=True)
    assert _propone(nueva)["MAT-CEM"] == D("65")
    assert _sin_nota(_pagina(client, etapa_2, nueva))


# Conectar mientras se genera: la obra no cambia de almacén entre que se decide si se resta la
# existencia y que se lee, así que nunca se resta la común sin decirlo.


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_conectar_la_obra_mientras_se_genera_espera_a_la_propuesta(monkeypatch, etapa_1):
    _entran(etapa_1, "50")
    sola = _obra("Cumbres Etapa 2", "-2")

    # Se detiene en cuanto pregunta si la obra comparte, y todavía no.
    detenida = hilos.detener(monkeypatch, almacenes, "comun")
    genera, conecta = hilos.la_segunda_espera(
        detenida, lambda: _generar(sola), lambda: _surte_tambien_a(etapa_1.obra, sola.obra)
    )
    propuesta = genera.resultado()
    conecta.resultado()

    # La de antes de conectarla: restó lo suyo, que es nada, y no los 50 del almacén común.
    assert _propone(propuesta) == {"MAT-CEM": D("80"), **LO_DEMAS}
    assert de_compras.sin_restar(propuesta, sola.insumo("MAT-CEM")) is None
    assert almacenes.de(sola.obra) == almacenes.de(etapa_1.obra)


@pytest.mark.django_db(transaction=True, serialized_rollback=True)
def test_generar_mientras_se_conecta_la_obra_espera_y_ya_no_resta(etapa_1):
    _entran(etapa_1, "50")
    sola = _obra("Cumbres Etapa 2", "-2")

    with transaction.atomic():
        _surte_tambien_a(etapa_1.obra, sola.obra)
        genera = hilos.en_otro_hilo(lambda: _generar(sola))
        hilos.esperan_un_candado(1)
    propuesta = genera.resultado()

    assert _propone(propuesta) == {"MAT-CEM": D("80"), **LO_DEMAS}
    assert de_compras.sin_restar(propuesta, sola.insumo("MAT-CEM")) == de_compras.SinRestar(
        D("50"), "bulto", comun=True
    )


# El programa de suministros.


def test_el_programa_de_suministros_ensena_la_existencia_comun_y_lo_dice(
    client, etapa_1, etapa_2, fresnos
):
    _entran(etapa_1, "50")
    _entran(fresnos, "35")

    def suministros(g) -> str:
        client.force_login(g.residente)
        return client.get(reverse("programa:suministros", args=[g.obra.pk])).text

    def existencia(g, html: str) -> str:
        fila = elemento(html, f"[data-insumo={g.insumo('MAT-CEM').pk}]")
        return texto(elemento(fila, "[data-existencia]"))

    for etapa in (etapa_1, etapa_2):
        html = suministros(etapa)
        assert existencia(etapa, html) == "Existencia 50 bulto"
        assert texto(elemento(html, NOTA_DE_SUMINISTROS)) == (
            "La existencia es la del almacén común, la misma para todas sus obras: al generar la "
            "requisición propuesta no se resta."
        )
    html = suministros(fresnos)
    assert existencia(fresnos, html) == "Existencia 35 bulto"
    assert not elementos(html, NOTA_DE_SUMINISTROS) and "común" not in html
