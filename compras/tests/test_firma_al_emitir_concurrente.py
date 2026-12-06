"""Una emisión y un cambio de la firma de autorización de la misma obra no se cruzan (spec #28,
ticket #29): la emisión toma la empresa al último, para el folio, y después la fila de la firma
de su obra para copiarla; guardar o quitar la firma toma esa fila como único candado
(`firmas_de_autorizacion.bloquear`, ADR 0010). La que llega segunda espera a la primera: el
pedido sale con la firma completa de antes o con la de después, nunca con una mezcla. Dos
cambios de firma tampoco se cruzan, y dos altas a la vez de la primera firma de una obra dejan
una sola. La obra no se bloquea.

Cada operación se detiene en cuanto tiene el candado de la firma (justo después de
`firmas_de_autorizacion.bloquear`), y la otra debe esperarlo."""

import re
from decimal import Decimal as D

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from compras import (
    cotizaciones,
    empresas,
    firmas_de_autorizacion,
    pedidos,
    proveedores,
    requisiciones,
)
from compras.cotizaciones import Precio
from compras.models import FirmaDeAutorizacion
from compras.tests.imagenes_de_la_empresa import con_firma, firma_de, subir
from compras.tests.utiles import MOTIVO_DE_AUTORIZACION, arboleda
from cuentas.models import Cambio
from obras.tests.utiles import crear_administrador, crear_obra
from tests import hilos
from tests.imagenes import png

pytestmark = pytest.mark.django_db(transaction=True, serialized_rollback=True)

GERENTE = "Gerente de obra"
DIRECTOR = "Director de obra"
DANIEL = "Daniel Reyes Luna"


@pytest.fixture
def g():
    return arboleda()


@pytest.fixture
def admin():
    return crear_administrador()


@pytest.fixture
def imagen_1(admin, g, archivos_en_memoria) -> str:
    """Arboleda con la firma de «Gerente de obra» (imagen 1); devuelve la clave de la imagen."""
    return con_firma(
        archivos_en_memoria, admin, g.obra, png(1040, 360), cargo=GERENTE, nombre=DANIEL
    )[0]


@pytest.fixture
def robledo(admin):
    return empresas.dar_de_alta(admin, "Constructora Robledo SA", clave="CA", rfc="CAA010101AB1")


def _por_autorizar(g, robledo):
    """3 bultos a 195 (678.60 con IVA) en la obra de `g`, con umbral de 500."""
    g.obra.umbral_de_autorizacion = D("500")
    g.obra.save()
    cemex = proveedores.obtener_o_dar_de_alta(g.compras, "Cemex")
    requisicion = requisiciones.crear(g.residente, g.obra)
    requisiciones.agregar(requisicion, [g.muros(1)], g.insumo("MAT-CEM"), D("3"), motivo="P")
    requisiciones.enviar(g.residente, requisicion)
    cotizaciones.capturar(g.compras, g.obra, cemex, [Precio(g.insumo("MAT-CEM"), D("195"))])
    return pedidos.crear(
        g.compras,
        g.obra,
        cemex,
        robledo,
        pedidos.propuesta(g.obra, cemex),
        motivo_de_autorizacion=MOTIVO_DE_AUTORIZACION,
    )


@pytest.fixture
def por_autorizar(g, robledo, imagen_1):
    """El pedido de 678.60 de Arboleda, ya con su firma de «Gerente de obra»."""
    return _por_autorizar(g, robledo)


def _firma_del(pedido) -> tuple[str, str, str]:
    pedido.refresh_from_db()
    return pedido.firma, pedido.cargo_de_la_firma, pedido.nombre_de_la_firma


def _a_director_con_la_imagen_2(admin, g, archivos_en_memoria):
    """El cambio de la firma de Arboleda a «Director de obra» con otra imagen, listo para correr."""
    ficha = subir(archivos_en_memoria, firmas_de_autorizacion.prefijo(g.obra), png(700, 200))
    return lambda: firmas_de_autorizacion.guardar(
        admin, g.obra, cargo=DIRECTOR, nombre=DANIEL, ficha=ficha
    )


def test_la_firma_que_cambia_mientras_se_emite_espera_y_el_pedido_sale_con_la_de_antes(
    g, admin, imagen_1, por_autorizar, archivos_en_memoria, monkeypatch
):
    detenida = hilos.detener(monkeypatch, firmas_de_autorizacion, "bloquear")

    autorizar, guardar = hilos.la_segunda_espera(
        detenida,
        lambda: pedidos.autorizar(g.direccion, por_autorizar),
        _a_director_con_la_imagen_2(admin, g, archivos_en_memoria),
    )

    autorizar.resultado()
    guardar.resultado()
    assert _firma_del(por_autorizar) == (imagen_1, GERENTE, DANIEL)
    imagen_2, cargo, nombre = firma_de(g.obra)
    assert (cargo, nombre) == (DIRECTOR, DANIEL) and imagen_2 not in ("", imagen_1)


def test_el_pedido_que_se_emite_mientras_cambia_la_firma_espera_y_sale_con_la_de_despues(
    g, admin, imagen_1, por_autorizar, archivos_en_memoria, monkeypatch
):
    detenida = hilos.detener(monkeypatch, firmas_de_autorizacion, "bloquear")

    guardar, autorizar = hilos.la_segunda_espera(
        detenida,
        _a_director_con_la_imagen_2(admin, g, archivos_en_memoria),
        lambda: pedidos.autorizar(g.direccion, por_autorizar),
    )

    guardar.resultado()
    autorizar.resultado()
    imagen_2 = firma_de(g.obra)[0]
    assert imagen_2 not in ("", imagen_1)
    assert _firma_del(por_autorizar) == (imagen_2, DIRECTOR, DANIEL)


def test_el_pedido_que_se_emite_mientras_se_quita_la_firma_espera_y_sale_sin_ella(
    g, admin, por_autorizar, monkeypatch
):
    detenida = hilos.detener(monkeypatch, firmas_de_autorizacion, "bloquear")

    quitar, autorizar = hilos.la_segunda_espera(
        detenida,
        lambda: firmas_de_autorizacion.quitar(admin, g.obra),
        lambda: pedidos.autorizar(g.direccion, por_autorizar),
    )

    quitar.resultado()
    autorizar.resultado()
    assert _firma_del(por_autorizar) == ("", "", "")


def test_el_cargo_que_se_guarda_mientras_se_quita_la_firma_espera_y_no_la_revive(
    g, admin, imagen_1, monkeypatch
):
    # Guardar sin imagen nueva conserva la que la obra tiene: si la leyera sin esperar a que la
    # quiten, la volvería a poner.
    detenida = hilos.detener(monkeypatch, firmas_de_autorizacion, "bloquear")

    quitar, guardar = hilos.la_segunda_espera(
        detenida,
        lambda: firmas_de_autorizacion.quitar(admin, g.obra),
        lambda: firmas_de_autorizacion.guardar(admin, g.obra, cargo=DIRECTOR, nombre=DANIEL),
    )

    quitar.resultado()
    with pytest.raises(firmas_de_autorizacion.FirmaRechazada, match="Sube la imagen de la firma"):
        guardar.resultado()
    assert firma_de(g.obra) == ("", "", "")


def test_dos_altas_a_la_vez_de_la_primera_firma_de_cumbres_dejan_una_sola(
    admin, archivos_en_memoria, monkeypatch
):
    cumbres = crear_obra("Cumbres")
    fichas = [
        subir(archivos_en_memoria, firmas_de_autorizacion.prefijo(cumbres), png(600, 300))
        for _ in range(2)
    ]
    # La primera ve que Cumbres no tiene firma y se detiene ahí; la segunda la da de alta entera.
    detenida = hilos.detener(monkeypatch, firmas_de_autorizacion, "bloquear")
    primera = hilos.en_otro_hilo(
        lambda: firmas_de_autorizacion.guardar(
            admin, cumbres, cargo="Superintendente", ficha=fichas[0]
        )
    )
    detenida.esperar()
    try:
        segunda = hilos.en_otro_hilo(
            lambda: firmas_de_autorizacion.guardar(
                admin, cumbres, cargo="Residente general", ficha=fichas[1]
            )
        )
        segunda.resultado()
    finally:
        detenida.soltar()

    primera.resultado()  # sin error de la base
    assert FirmaDeAutorizacion.objects.filter(obra=cumbres).count() == 1
    assert firma_de(cumbres)[1:] == ("Superintendente", "")
    historial = list(
        Cambio.objects.filter(descripcion__contains="Cumbres")
        .order_by("pk")
        .values_list("descripcion", flat=True)
    )
    assert historial == [
        "Puso la firma de autorización de la obra «Cumbres»: Residente general.",
        "Cambió la firma de autorización con otra imagen de la obra «Cumbres»: Superintendente.",
    ]


# Qué filas se bloquean y en qué orden.


def _candados(consultas) -> list[str]:
    """Las tablas que bloquea cada consulta, en orden."""
    return [
        hallado.group(1)
        for consulta in consultas
        if (hallado := re.search(r'FOR (?:NO KEY )?UPDATE OF "(\w+)"', consulta["sql"]))
    ]


def test_la_emision_bloquea_la_empresa_y_despues_la_firma_y_no_la_obra(g, por_autorizar):
    with CaptureQueriesContext(connection) as consultas:
        pedidos.autorizar(g.direccion, por_autorizar)

    candados = _candados(consultas)
    assert candados[-2:] == ["compras_empresa", "compras_firmadeautorizacion"]
    assert candados.count("compras_firmadeautorizacion") == 1
    assert "obras_obra" not in candados
    assert _firma_del(por_autorizar)[1] == GERENTE  # control: la copió


def test_guardar_o_quitar_la_firma_bloquea_solo_su_fila(g, admin, imagen_1, archivos_en_memoria):
    cumbres = crear_obra("Cumbres")
    ficha = subir(archivos_en_memoria, firmas_de_autorizacion.prefijo(cumbres), png(600, 300))

    with CaptureQueriesContext(connection) as al_dar_de_alta:
        firmas_de_autorizacion.guardar(admin, cumbres, cargo="Superintendente", ficha=ficha)
    with CaptureQueriesContext(connection) as al_cambiar:
        firmas_de_autorizacion.guardar(admin, g.obra, cargo=DIRECTOR, nombre=DANIEL)
    with CaptureQueriesContext(connection) as al_quitar:
        firmas_de_autorizacion.quitar(admin, g.obra)

    # La primera alta la busca, la crea y la toma; las demás solo la toman.
    assert _candados(al_dar_de_alta) == ["compras_firmadeautorizacion"] * 2
    assert _candados(al_cambiar) == ["compras_firmadeautorizacion"]
    assert _candados(al_quitar) == ["compras_firmadeautorizacion"]
    # Control: sí la dio de alta, la cambió y la quitó.
    assert firma_de(cumbres)[1] == "Superintendente"
    assert firma_de(g.obra) == ("", "", "")


def test_con_la_fila_de_arboleda_tomada_cumbres_cambia_su_firma_emite_y_la_quita_sin_esperar(
    g, admin, imagen_1, robledo, archivos_en_memoria, monkeypatch
):
    c = arboleda(obra="Cumbres", sufijo="-cumbres")
    con_firma(archivos_en_memoria, admin, c.obra, png(600, 300), cargo="Superintendente")
    de_cumbres = _por_autorizar(c, robledo)

    def lo_de_cumbres():
        firmas_de_autorizacion.guardar(admin, c.obra, cargo="Residente general")
        pedidos.autorizar(c.direccion, de_cumbres)
        firmas_de_autorizacion.quitar(admin, c.obra)

    detenida = hilos.detener(monkeypatch, firmas_de_autorizacion, "bloquear")
    de_arboleda = hilos.en_otro_hilo(_a_director_con_la_imagen_2(admin, g, archivos_en_memoria))
    detenida.esperar()  # Arboleda ya tiene tomada la fila de su firma
    try:
        cumbres = hilos.en_otro_hilo(lo_de_cumbres)
        # Se pregunta antes de que Arboleda se suelte sola (a los `hilos.PAUSA` s): después,
        # Cumbres terminaría aunque la hubiera esperado.
        sin_esperar = cumbres.termina_en(hilos.PAUSA / 2)
        arboleda_seguia_detenida = not de_arboleda.termina_en(0)
    finally:
        detenida.soltar()
    de_arboleda.resultado()
    cumbres.resultado()
    assert sin_esperar, "lo de Cumbres esperó a que Arboleda soltara la fila de su firma"
    assert arboleda_seguia_detenida  # control: Arboleda tuvo su fila tomada todo ese tiempo
    assert _firma_del(de_cumbres)[1:] == ("Residente general", "")
    assert firma_de(c.obra) == ("", "", "")
    assert firma_de(g.obra)[1] == DIRECTOR
