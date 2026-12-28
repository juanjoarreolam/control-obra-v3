"""Lo común de las pruebas de los contratos con contratistas: una obra con el prototipo
sintético de cuatro niveles («Muro PB» a «Muro N3») en tres edificios, con control de obra,
residente y dirección; `accesos` le suma un presupuesto de urbanización, sin lotes; `el_c1` y
`el_c2`, los contratos del caso base de la spec #805. O, en vez del prototipo, el caso base de la
spec #824 (`muro_n1`, `utiles.muro_n1_y_escaleras`), con su destajo D-1 y su subcontrato S-1."""

import datetime
from decimal import Decimal

import pytest

from avance.tests.utiles import el_maistro
from compras.models import Empresa
from obras.tests.utiles import asignar, crear_obra, crear_usuario
from presupuesto import partidas, vigente
from presupuesto.tests.utiles import (
    de_otro_archivo,
    prototipo_de_cuatro_niveles,
    publicar_sintetico,
    renglon_de_opus,
)
from subcontratos import contratos, estimaciones
from subcontratos.tests.utiles import (
    FIERRO,
    FONDO,
    HERRERIA,
    a_mediodia,
    autorizado,
    con_alcance,
    con_rol,
    contrato,
    del_c2,
    del_caso_base,
    en_lotes,
    estimacion_autorizada,
    publicar_muro_n1,
)
from tests.fotos_de_avance import capturar_con_foto


@pytest.fixture
def obra():
    return crear_obra()


@pytest.fixture
def control(obra):
    usuario = crear_usuario("control")
    asignar(usuario, "control-de-obra", obra)
    return usuario


@pytest.fixture
def residente(obra):
    usuario = crear_usuario("residente")
    asignar(usuario, "residente", obra)
    return usuario


@pytest.fixture
def direccion(obra):
    usuario = crear_usuario("direccion")
    asignar(usuario, "direccion", obra)
    return usuario


@pytest.fixture
def otro_residente(obra):
    usuario = crear_usuario("otro-residente")
    asignar(usuario, "residente", obra)
    return usuario


@pytest.fixture
def contabilidad_de_serie(obra):
    usuario = crear_usuario("contabilidad-de-serie")
    asignar(usuario, "contabilidad", obra)
    return usuario


@pytest.fixture
def gerente(obra, direccion):
    """El «gerente» de la spec #805: un rol a la medida, «Gerente de obra», que ve, edita y
    autoriza contratos con contratistas y ve costos, sin ser dirección."""
    return con_rol(
        obra,
        direccion,
        "Gerente de obra",
        "subcontratos.ver",
        "subcontratos.editar",
        "subcontratos.autorizar",
        "costos.ver",
    )


@pytest.fixture
def presupuesto(obra, control):
    return prototipo_de_cuatro_niveles(obra, control, edificios=3)


@pytest.fixture
def muros(presupuesto):
    """Las posiciones por nombre: «Muro PB» … «Muro N3»."""
    return {p.nombre: p for p in vigente.posiciones(presupuesto)}


@pytest.fixture
def pb(muros):
    return muros["Muro PB"]


@pytest.fixture
def accesos(obra, control, presupuesto):
    """Un presupuesto de urbanización, «Accesos», en la misma obra que el de vivienda: no tiene
    lotes y sus posiciones son los Edificios 1 y 2."""
    urbanizacion = publicar_sintetico(
        obra, de_otro_archivo("Accesos"), nivel_de_lotificacion=None
    ).presupuesto
    partidas.elegir(control, urbanizacion, [renglon_de_opus(urbanizacion, n) for n in (10, 20)])
    return urbanizacion


@pytest.fixture
def el_c1(obra, control, direccion, muros, time_machine):
    """El C-1 del caso base de la spec #805 (`utiles.del_caso_base`), nuevo, con su anticipo de
    30 000 del 5 oct: lo dan de alta y lo autorizan el 6 oct al mediodía (las 18:00 en UTC), la
    hora en que se queda la prueba."""
    time_machine.move_to(datetime.datetime(2026, 10, 6, 18, tzinfo=datetime.UTC), tick=False)
    return del_caso_base(obra, control, direccion, muros)


@pytest.fixture
def el_c2(obra, control, direccion, muros, el_c1):
    """El C-2 del caso base (`utiles.del_c2`), que ya iba, con el mismo anticipo: el mismo día y
    a la misma hora que el C-1."""
    return del_c2(obra, control, direccion, muros)


@pytest.fixture
def con_la_tercera(obra, control, residente, direccion, muros, archivos_en_memoria, time_machine):
    """El C-1 con el borrador de su Estimación 3, el 9 oct al mediodía (ticket #194): importe
    $100,000.00 (medio «Muro PB» del Edificio 1), amortización $20,000.00, IVA de 16 % $12,800.00,
    «Fondo de garantía» de 5 % $5,000.00 y la deducción «Material» de $7,800.00, líquido
    $80,000.00. Las dos primeras, autorizadas, le retuvieron $20,000.00 de fondo, por devolver."""

    def capturar(posicion, edificio, paso):
        capturar_con_foto(
            archivos_en_memoria,
            residente,
            obra,
            en_lotes(muros[posicion], edificio),
            paso,
            maistro=el_maistro(obra),
        )

    a_mediodia(time_machine, 6)
    elegido = contrato(obra, control, retenciones=[contratos.RetencionDelAlta(FONDO, Decimal("5"))])
    for posicion in ("Muro PB", "Muro N1"):
        con_alcance(elegido, muros[posicion], Decimal("200000"), 1, 2)
    # De un monto de $800,000.00: amortiza 20 %.
    anticipo = contratos.Anticipo(Decimal("160000"), datetime.date(2026, 10, 6))
    contratos.editar(control, elegido, anticipo)
    autorizado(elegido, control, direccion)
    for edificio, dia in ((1, 7), (2, 8)):
        a_mediodia(time_machine, dia)
        capturar("Muro N1", edificio, 100)
        estimacion_autorizada(elegido, control, direccion)
    a_mediodia(time_machine, 9)
    capturar("Muro PB", 1, 50)
    estimaciones.agregar_deduccion(control, elegido, texto="Material", monto=Decimal("7800"))
    return elegido


# Lo que comparten las pruebas de autorizar solo lo que se vio (spec #186).


@pytest.fixture
def el_6_de_octubre(time_machine):
    """El reloj, quieto, el 6 oct al mediodía."""
    a_mediodia(time_machine, 6)


@pytest.fixture
def de_direccion(client, direccion):
    """El cliente de dirección: sus pestañas."""
    client.force_login(direccion)
    return client


@pytest.fixture
def de_beto(client, obra, direccion):
    """El cliente de Beto: autoriza contratos en la obra sin ver costos."""
    beto = con_rol(obra, direccion, "Beto", "subcontratos.ver", "subcontratos.autorizar")
    client.force_login(beto)
    return client


@pytest.fixture
def capturar(obra, residente, pb, archivos_en_memoria):
    """El residente captura «Muro PB» de un edificio en ese paso."""

    def _capturar(edificio: int, paso: int):
        lote, maistro = en_lotes(pb, edificio), el_maistro(obra)
        capturar_con_foto(archivos_en_memoria, residente, obra, lote, paso, maistro=maistro)

    return _capturar


@pytest.fixture
def c1_por_autorizar(obra, control, residente, direccion, muros, archivos_en_memoria):
    """El C-1 por autorizar del ticket #195, por $82,000.00: «Muro PB» a $40,000.00 por lote en el
    Lote 1 (25 %: cuenta $30,000.00) y el Lote 2 (0 %: cuenta $40,000.00) y $12,000.00 ya
    estimados. IVA de 16 %, «Fondo de garantía» de 5 % con $3,000.00 retenidos al alta, empresa
    «Constructora Encinal», 30 días de crédito y un anticipo de $20,000.00 del 5 oct. Lo capturó
    y lo envió control de obra."""
    muro = muros["Muro PB"]
    maistro = el_maistro(obra)
    capturar_con_foto(archivos_en_memoria, residente, obra, en_lotes(muro, 1), 25, maistro=maistro)
    encinal = Empresa.objects.create(nombre="Constructora Encinal", clave="CE", rfc="CEN010101AB1")
    elegido = contrato(
        obra,
        control,
        retenciones=[contratos.RetencionDelAlta(FONDO, Decimal("5"), Decimal("3000"))],
        empresa=encinal,
        dias_de_credito=30,
        ya_estimado=Decimal("12000"),
    )
    con_alcance(elegido, muro, Decimal("40000"), 1, 2)
    anticipo = contratos.Anticipo(Decimal("20000"), datetime.date(2026, 10, 5))
    contratos.editar(control, elegido, anticipo)
    contratos.enviar(control, elegido)
    elegido.refresh_from_db()
    return elegido


@pytest.fixture
def c1_con_dos_cambios(obra, control, direccion, muros):
    """El C-1 del ticket #196, autorizado: «Muro PB» a $40,000.00 por lote en los Lotes 1 y 2, en
    0 %. Control de obra propuso dos cambios, por autorizar: el 1 sube el precio a $45,000.00 y el 2
    mete los Lotes 3 y 4 (pide un `presupuesto` de cuatro edificios o más)."""
    muro = muros["Muro PB"]
    elegido = con_alcance(contrato(obra, control), muro, Decimal("40000"), 1, 2)
    autorizado(elegido, control, direccion)
    contratos.proponer_cambio(
        control, elegido, "Sube el precio", contratos.Precio(muro.clave, Decimal("45000"))
    )
    contratos.proponer_cambio(
        control,
        elegido,
        "Entran los Lotes 3 y 4",
        contratos.Entra(muro.clave, en_lotes(muro, 3, 4)),
    )
    return elegido


@pytest.fixture
def otra_obra(direccion):
    """Una segunda obra, con su control de obra y un edificio, donde dirección también autoriza."""
    obra = crear_obra("Valle del Sur")
    control = crear_usuario("control-valle")
    asignar(control, "control-de-obra", obra)
    asignar(direccion, "direccion", obra)
    presupuesto = prototipo_de_cuatro_niveles(obra, control, edificios=1)
    muros = {p.nombre: p for p in vigente.posiciones(presupuesto)}
    return obra, control, muros


@pytest.fixture
def muro_n1(obra, control):
    """El caso base de la spec #824 publicado en la obra (`utiles.publicar_muro_n1`): sus
    posiciones por nombre."""
    return publicar_muro_n1(obra, control)


@pytest.fixture
def d1(obra, control, muro_n1):
    """El destajo D-1 del caso base: «Fierro» en los Edificios 1 y 3 a $3,200."""
    destajo = contrato(obra, control, tipo="destajo")
    return con_alcance(destajo, muro_n1[FIERRO], Decimal("3200"), 1, 3)


@pytest.fixture
def s1(obra, control, muro_n1):
    """El subcontrato S-1 del caso base: «Fierro» en el Edificio 2 a $15,000."""
    return con_alcance(contrato(obra, control, HERRERIA), muro_n1[FIERRO], Decimal("15000"), 2)
