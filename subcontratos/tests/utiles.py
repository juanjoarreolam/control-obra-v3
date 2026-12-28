"""Contratos con contratistas inventados para las pruebas (nunca datos reales), el caso base de la
spec #824 (`muro_n1_y_escaleras`) y el subcontrato de los datos comunes de la spec #3
(`de_la_spec_3`), con lo que piden las pruebas de sus migraciones (`autorizada_a_mano`; la base
como estaba antes, con `tests.migraciones.como_antes`) y las de lo devuelto de más
(`devolucion_en_la_base`)."""

import datetime
from decimal import Decimal

import pytest
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from compras.models import Empresa
from cuentas.models import Contratista, Rol
from obras.asignaciones import asignar_rol
from obras.models import Asignacion
from obras.tests.utiles import crear_usuario
from presupuesto import partidas, vigente
from presupuesto.tests import opus_sintetico
from presupuesto.tests.utiles import (
    agrupador_sintetico,
    archivo_sintetico,
    con_totales,
    concepto_sintetico,
    publicar_sintetico,
    renglon_de_opus,
)
from subcontratos import contratos, estimaciones, pagos
from subcontratos.models import (
    DevolucionDeRetencion,
    EstadoDeEstimacion,
    EstimacionDeSubcontrato,
    PagoDelContrato,
)
from tests.elementos import elemento
from tests.envio import como_datos, envio_al_abrir, lo_que_manda

BLOCK = "Block y Acabados del Norte"
HERRERIA = "Herrería Hermanos Soto"

# Los motivos de los rechazos de la spec #805: el del contrato y el del cambio.
FALTAN_PRECIOS = "Faltan los precios del Muro N1"
NO_SE_JUSTIFICA = "No se justifica"


def contratista(nombre: str = BLOCK) -> Contratista:
    return Contratista.objects.get_or_create(nombre=nombre)[0]


# Las empresas de la spec #35 (Pagos), con la clave y el RFC con que las dan de alta las pruebas
# de compras: si otra prueba ya dio de alta la misma, se toma esa.
ROBLEDO, CIMA = "Constructora Robledo", "Inmobiliaria Zafiro"
_DE_CADA_EMPRESA = {ROBLEDO: ("CA", "CAA010101AB1"), CIMA: ("CIMA", "IZA180101AB1")}


def empresa(nombre: str = ROBLEDO) -> Empresa:
    """La empresa `nombre` (Robledo o CIMA), hecha directo en la base si aún no existe una con su
    nombre, su clave o su RFC (la de otra prueba, «Constructora Robledo SA de CV» con clave CA)."""
    clave, rfc = _DE_CADA_EMPRESA[nombre]
    misma = Q(nombre__iexact=nombre) | Q(clave__iexact=clave) | Q(rfc=rfc)
    return Empresa.objects.filter(misma).first() or Empresa.objects.create(
        nombre=nombre, clave=clave, rfc=rfc
    )


def contrato(
    obra,
    quien,
    de: str = BLOCK,
    *,
    tipo="subcontrato",
    retencion=Decimal("5"),
    retencion_acumulada=Decimal("0"),
    **datos,
):
    """Un contrato en borrador del contratista `de` (se crea si no existe), con IVA de 16 %, a
    nombre de Robledo (`empresa`) y de contado, salvo que `datos` diga otra cosa. Sin
    `retenciones` en `datos`, lleva solo su «Retención» (`solo_la_retencion`): de `retencion` %
    (5 %) y `retencion_acumulada` retenido a la fecha de alta."""
    datos = {"iva": Decimal("16"), "dias_de_credito": 0, **datos}
    datos.setdefault("empresa", empresa())
    datos.setdefault("retenciones", solo_la_retencion(retencion, retencion_acumulada))
    return contratos.dar_de_alta(quien, obra, tipo=tipo, contratista=contratista(de), **datos)


def solo_la_retencion(porcentaje, retenido=0) -> list[contratos.RetencionDelAlta]:
    """La «Retención» (`contratos.RETENCION`) de ese % y lo retenido a la fecha de alta, como la
    recibe el alta; ninguna con los dos en cero."""
    if not (porcentaje or retenido):
        return []
    return [contratos.RetencionDelAlta(contratos.RETENCION, Decimal(porcentaje), Decimal(retenido))]


# Los datos comunes de la spec #3 (retenciones al contratista): un subcontrato con IVA de 16 % y
# «Fondo de garantía» de 5 % y «Vicios ocultos» de 2 %; su periodo, «Muro PB» del Edificio 1 a
# $12,345.67 a 100 %, con una amortización de $1,234.57 (subtotal $11,111.10, IVA $1,777.78) y una
# deducción de $150.00. Fondo retiene $617.28, Vicios $246.91 y el líquido es $11,874.69.
FONDO, VICIOS = "Fondo de garantía", "Vicios ocultos"
FONDO_Y_VICIOS = (
    contratos.RetencionDelAlta(FONDO, Decimal("5")),
    contratos.RetencionDelAlta(VICIOS, Decimal("2")),
)
# Las mismas, en un contrato que ya iba: con $3,000.00 de Fondo retenidos a la fecha de alta.
FONDO_DE_ANTES_Y_VICIOS = (
    contratos.RetencionDelAlta(FONDO, Decimal("5"), Decimal("3000")),
    contratos.RetencionDelAlta(VICIOS, Decimal("2")),
)


def a_mediodia(time_machine, dia: int) -> None:
    """El reloj, quieto, en el `dia` de octubre de 2026 a mediodía (las 18:00 en UTC)."""
    time_machine.move_to(datetime.datetime(2026, 10, dia, 18, tzinfo=datetime.UTC), tick=False)


def de_la_spec_3(
    obra,
    control,
    direccion,
    muros,
    retenciones=FONDO_Y_VICIOS,
    *edificios: int,
    precio: str = "12345.67",
    anticipo_del: int | None = None,
):
    """El subcontrato de los datos comunes de la spec #3, autorizado: IVA de 16 %, sus
    `retenciones`, «Muro PB» a `precio` en los `edificios` (el 1, si no se dicen) y, con
    `anticipo_del` (un día de octubre de 2026), el anticipo de $1,234.57 de ese día que da su
    amortización. De un contrato que ya iba solo cuenta el anticipo posterior al día de su alta."""
    elegido = contrato(obra, control, retenciones=list(retenciones))
    con_alcance(elegido, muros["Muro PB"], Decimal(precio), *(edificios or (1,)))
    if anticipo_del is not None:
        fecha = datetime.date(2026, 10, anticipo_del)
        contratos.editar(elegido.creado_por, elegido, contratos.Anticipo(Decimal("1234.57"), fecha))
    return autorizado(elegido, control, direccion)


def autorizada_a_mano(
    elegido, quien, numero: int, liquido: str, *, por_amortizar_inicial: str = "0"
) -> EstimacionDeSubcontrato:
    """La estimación `numero` del contrato, autorizada, hecha directo en la base con los montos
    de los datos comunes de la spec #3 congelados (importe $12,345.67, amortización $1,234.57, IVA
    $1,777.78), su `liquido` y sin retenciones: las pruebas de las migraciones le ponen las suyas
    como las había."""
    return EstimacionDeSubcontrato.objects.create(
        contrato=elegido,
        numero=numero,
        estado=EstadoDeEstimacion.AUTORIZADA,
        inicio=datetime.date(2026, 10, numero),
        fin=datetime.date(2026, 10, numero),
        importe=Decimal("12345.67"),
        por_descontar=Decimal("0"),
        amortizacion_calculada=Decimal("1234.57"),
        tasa_de_iva=Decimal("16"),
        iva=Decimal("1777.78"),
        liquido=Decimal(liquido),
        monto_del_contrato=Decimal("100000"),
        por_amortizar_inicial=Decimal(por_amortizar_inicial),
        enviada_por=quien,
        enviada_en=timezone.now(),
        autorizada_por=quien,
        autorizada_en=timezone.now(),
    )


def devolucion_en_la_base(estimacion, nombre: str, monto: str) -> DevolucionDeRetencion:
    """Una devolución de `monto` de la retención `nombre` de su contrato en `estimacion`, puesta
    directo en la base, sin el tope de la app: así se arma lo devuelto de más, que la app no deja
    capturar (`estimaciones.agregar_devolucion`). De dónde sale lo dice
    `caratula.SaldoDeRetencion`."""
    return DevolucionDeRetencion.objects.create(
        estimacion=estimacion,
        retencion=estimacion.contrato.retenciones.get(nombre=nombre),
        monto=Decimal(monto),
    )


def en_lotes(posicion, *numeros: int) -> list:
    """Las partidas de la posición en los lotes «Entrega de Edificio n» de esos números."""
    nombres = {f"Entrega de Edificio {n}" for n in numeros}
    return [p for p in posicion.partidas if p.lote.nombre in nombres]


def con_alcance(elegido, posicion, precio, *numeros: int):
    """Agrega al borrador la posición a ese precio en esos edificios."""
    contratos.editar(
        elegido.creado_por,
        elegido,
        contratos.Entra(posicion.clave, en_lotes(posicion, *numeros), precio),
    )
    return elegido


def autorizado(elegido, quien, direccion):
    """Envía el borrador (`quien`) y dirección lo autoriza."""
    contratos.enviar(quien, elegido)
    contratos.autorizar(direccion, elegido)
    elegido.refresh_from_db()
    return elegido


def del_caso_base(
    obra,
    control,
    direccion,
    muros,
    de: str = BLOCK,
    edificio: int = 1,
    *,
    anticipos=((30000, 5),),
    autorizar: bool = True,
    **saldos,
):
    """Un contrato del caso base de la spec #805, autorizado: de 100 000 entre lo que ya traía
    estimado y su alcance («Muro PB» a 40 000 y «Muro N1» al resto, en el `edificio`), con IVA de
    16 %, retención de 5 %, sus `saldos` a la fecha de alta y `anticipos` de (monto, día de
    octubre de 2026): el C-1 nuevo y el C-2 que ya iba, cada uno con 30 000 del 5 oct. Sin
    `autorizar`, `control` lo envía y queda por autorizar."""
    elegido = contrato(obra, control, de, **saldos)
    con_alcance(elegido, muros["Muro PB"], Decimal("40000"), edificio)
    resto = Decimal("60000") - saldos.get("ya_estimado", 0)
    con_alcance(elegido, muros["Muro N1"], resto, edificio)
    for monto, dia in anticipos:
        contratos.editar(
            elegido.creado_por,
            elegido,
            contratos.Anticipo(Decimal(monto), datetime.date(2026, 10, dia)),
        )
    if not autorizar:
        contratos.enviar(control, elegido)
        return elegido
    return autorizado(elegido, control, direccion)


def del_c2(obra, control, direccion, muros, **cambios):
    """El C-2 del caso base, de Herrería Hermanos Soto en el Edificio 2, que ya iba: importe ya
    estimado 40 000, saldo del anticipo por amortizar 12 000 y retención 0."""
    datos = {"ya_estimado": Decimal("40000"), "anticipo_por_amortizar": Decimal("12000")}
    return del_caso_base(obra, control, direccion, muros, HERRERIA, 2, **(datos | cambios))


def anticipo_por_cambio(elegido, control, direccion, monto, dia: int):
    """Un cambio autorizado que le agrega al contrato un anticipo de `monto` del `dia` de oct."""
    cambio = contratos.proponer_cambio(
        control,
        elegido,
        "Otro anticipo",
        contratos.Anticipo(Decimal(monto), datetime.date(2026, 10, dia)),
    )
    contratos.autorizar_cambio(direccion, cambio)
    return elegido


def cambio_de_iva(elegido, quien, porcentaje, descripcion: str = "Corrige el IVA"):
    """El cambio por autorizar que `quien` propone: el IVA del contrato pasa a `porcentaje`."""
    return contratos.proponer_cambio(
        quien, elegido, descripcion, contratos.Iva(Decimal(porcentaje))
    )


def iva_por_cambio(elegido, control, direccion, porcentaje):
    """Un cambio autorizado que pasa el IVA del contrato a `porcentaje`."""
    cambio = cambio_de_iva(elegido, control, porcentaje, f"El IVA pasa a {porcentaje} %")
    contratos.autorizar_cambio(direccion, cambio)
    elegido.refresh_from_db()
    return elegido


def sin_anticipo_por_cambio(elegido, control, direccion, anticipo):
    """Un cambio autorizado que le quita al contrato el `anticipo`."""
    cambio = contratos.proponer_cambio(
        control, elegido, "Se cancela", contratos.SinAnticipo(anticipo)
    )
    contratos.autorizar_cambio(direccion, cambio)
    return elegido


def pago_del_anticipo_de_antes_del_alta(elegido, quien, referencia: str = "SPEI 1"):
    """El pago de $34,800.00 del 5 oct del anticipo de 30 000 del C-2, de antes de su alta, como
    lo habría guardado la app antes de la spec #805 (hoy `pagos.registrar` no lo deja): sin pasar
    por `pagos`, y con la tasa que le dio la migración de la spec #846, el IVA de su contrato."""
    return PagoDelContrato.objects.create(
        contrato=elegido,
        fecha=datetime.date(2026, 10, 5),
        monto=Decimal("34800"),
        tasa_de_iva=elegido.iva,
        referencia=referencia,
        registrado_por=quien,
    )


# El caso base de la spec #846: el C-1, autorizado, con IVA de 8 %, retención de 5 % y un anticipo
# de $100,000.00 del 5 oct; su alcance, «Muro PB» a 400 000 y «Muro N1» a 600 000 en el Edificio
# 1, para que una estimación amortice menos que su importe. Cada caso del IVA del anticipo es
# (anticipo, IVA del contrato, pasos, documento): los pasos que le pasan en orden, el pago de un
# monto del anticipo (`PAGA`) o un cambio autorizado que pasa el IVA a un % (`CAMBIA_EL_IVA`), y
# lo que su documento «Anticipo» dice al final: (con IVA, pagado, saldo).
PAGA, CAMBIA_EL_IVA = "paga", "cambia el IVA"
CASOS_DEL_IVA_DEL_ANTICIPO = {
    "1-todo-pagado-y-cambia": (
        "100000",
        "8",
        [(PAGA, "108000"), (CAMBIA_EL_IVA, "16")],
        ("108000.00", "108000.00", "0.00"),
    ),
    "2-la-mitad-pagada-y-cambia": (
        "100000",
        "8",
        [(PAGA, "54000"), (CAMBIA_EL_IVA, "16")],
        ("112000.00", "54000.00", "58000.00"),
    ),
    "3-nada-pagado-y-cambia": (
        "100000",
        "8",
        [(CAMBIA_EL_IVA, "16")],
        ("116000.00", "0.00", "116000.00"),
    ),
    "4-todo-pagado-y-baja": (
        "100000",
        "16",
        [(PAGA, "116000"), (CAMBIA_EL_IVA, "8")],
        ("116000.00", "116000.00", "0.00"),
    ),
    "5-la-mitad-pagada-y-baja": (
        "100000",
        "16",
        [(PAGA, "58000"), (CAMBIA_EL_IVA, "8")],
        ("112000.00", "58000.00", "54000.00"),
    ),
    "6-va-y-regresa": (
        "100000",
        "8",
        [(PAGA, "54000"), (CAMBIA_EL_IVA, "16"), (CAMBIA_EL_IVA, "8")],
        ("108000.00", "54000.00", "54000.00"),
    ),
    "7-se-termina-de-pagar": (
        "100000",
        "8",
        [(PAGA, "54000"), (CAMBIA_EL_IVA, "16"), (PAGA, "58000")],
        ("112000.00", "112000.00", "0.00"),
    ),
    "8-sin-cambio-de-iva": (
        "100000",
        "8",
        [(PAGA, "54000")],
        ("108000.00", "54000.00", "54000.00"),
    ),
    "9-a-centavos": (
        "33333.33",
        "8",
        [(PAGA, "18000"), (CAMBIA_EL_IVA, "16")],
        ("37333.33", "18000.00", "19333.33"),
    ),
}

# Una prueba por caso, con sus cuatro datos como argumentos.
por_cada_caso_del_iva_del_anticipo = pytest.mark.parametrize(
    ("anticipo", "iva", "pasos", "documento"),
    list(CASOS_DEL_IVA_DEL_ANTICIPO.values()),
    ids=list(CASOS_DEL_IVA_DEL_ANTICIPO),
)


def con_anticipo(obra, control, direccion, muros, monto="100000", *, iva="8"):
    """El C-1 del caso base de la spec #846 (o con otro anticipo u otro IVA), autorizado."""
    elegido = contrato(obra, control, iva=Decimal(iva), retencion=Decimal("5"))
    con_alcance(elegido, muros["Muro PB"], Decimal("400000"), 1)
    con_alcance(elegido, muros["Muro N1"], Decimal("600000"), 1)
    contratos.editar(
        elegido.creado_por, elegido, contratos.Anticipo(Decimal(monto), datetime.date(2026, 10, 5))
    )
    return autorizado(elegido, control, direccion)


def pago_del_anticipo(quien, elegido, monto, referencia: str = "SPEI"):
    """`quien` registra un pago del anticipo de `monto` del 5 oct."""
    return pagos.registrar(
        quien,
        elegido,
        fecha=datetime.date(2026, 10, 5),
        monto=Decimal(monto),
        referencia=referencia,
    )


def con_los_pasos(elegido, control, direccion, contabilidad, pasos):
    """Le pasan al contrato los `pasos` de un caso del IVA del anticipo, en orden."""
    for numero, (que, valor) in enumerate(pasos, start=1):
        if que == PAGA:
            pago_del_anticipo(contabilidad, elegido, valor, f"SPEI {numero}")
        elif que == CAMBIA_EL_IVA:
            iva_por_cambio(elegido, control, direccion, valor)
        else:
            raise ValueError(f"Un paso es PAGA o CAMBIA_EL_IVA, no {que!r}.")
    return elegido


def estimacion_autorizada(elegido, quien, direccion):
    """Envía el borrador de estimación del contrato (`quien`) y dirección la autoriza."""
    enviada = estimaciones.enviar(quien, elegido)
    estimaciones.autorizar(direccion, enviada)
    enviada.refresh_from_db()
    return enviada


def con_rol(obra, direccion, nombre: str, *permisos: str):
    """Un usuario con un rol hecho para la prueba, `nombre`, con esos permisos en la obra (se lo
    asigna dirección)."""
    usuario = crear_usuario(nombre.lower())
    rol = Rol.objects.create(nombre=nombre, permisos=list(permisos))
    asignar_rol(direccion, usuario, rol, obra)
    return usuario


def solo_con(obra, direccion, usuario, *permisos: str) -> None:
    """Le cambia a `usuario` sus roles en la obra por uno hecho para la prueba, con solo esos
    permisos."""
    Asignacion.objects.filter(usuario=usuario, obra=obra).delete()
    rol = Rol.objects.create(nombre=f"Solo {usuario.username}", permisos=list(permisos))
    asignar_rol(direccion, usuario, rol, obra)


def capturado(obra, captura, posicion, edificio: int = 1, *, envia=None):
    """Un contrato de Block y Acabados del Norte que `captura` da de alta con `posicion` a 1 000
    en el `edificio`; si lo `envia` alguien, queda por autorizar (spec #805)."""
    elegido = con_alcance(contrato(obra, captura), posicion, Decimal("1000"), edificio)
    if envia is not None:
        contratos.enviar(envia, elegido)
        elegido.refresh_from_db()
    return elegido


def detalle(client, quien, elegido) -> str:
    """El detalle del contrato, como lo ve `quien`."""
    client.force_login(quien)
    respuesta = client.get(reverse("subcontratos:contrato", args=[elegido.pk]))
    assert respuesta.status_code == 200
    return respuesta.text


def envio_del_contrato(client, elegido) -> dict[str, list[str]]:
    """Lo que manda «Autorizar contrato», como lo pinta la página del contrato al abrirla con la
    sesión de `client`."""
    url = reverse("subcontratos:contrato", args=[elegido.pk])
    return envio_al_abrir(client, url, "[data-autorizar-contrato]")


def envio_del_cambio(client, cambio) -> dict[str, list[str]]:
    """Lo que manda «Autorizar cambio» de ese cambio, como lo pinta la página de su contrato al
    abrirla con la sesión de `client`."""
    respuesta = client.get(reverse("subcontratos:contrato", args=[cambio.contrato_id]))
    assert respuesta.status_code == 200
    del_cambio = elemento(respuesta.text, f"#cambio-{cambio.pk}")
    return como_datos(lo_que_manda(del_cambio, "[data-autorizar-cambio]"))


# El caso base de la spec #824 (`muro_n1_y_escaleras`): tres edificios, lotes «Entrega de
# Edificio 1», «2» y «3», y en cada uno el agrupador «MURO N1» con los conceptos «Fierro»,
# «Molde» y «Colado», y el agrupador «Escaleras» con un escalón. En la rama modelo (el Edificio
# 1), «Fierro», «Molde» y «Colado» se eligen como partidas de control y «Escaleras», como partida
# (`publicar_muro_n1`). Por lote, «Fierro»:
#
#     Lote   Material   MO a salario base   MO a salario real   Herramienta (%)mo, tipo 2
#     E1     10,000     3,000               4,500               135
#     E2     10,000     3,000               4,500               135
#     E3     12,000     3,600               5,400               162
#
# Completo sin la bolsa, 14,500, 14,500 y 17,400; con ella, 14,635, 14,635 y 17,562. «Molde», en
# cada lote: 1,200 de mano de obra a salario base (1,800 a salario real) y 600 de material, no los
# 500 de la spec: con cantidades exactas no caben a la vez 500 de material y el borde de $1,200.01
# de mano de obra (`molde_en_el_3`). «Colado» y el escalón son solo material. El destajo D-1 tiene
# «Fierro» en los Edificios 1 y 3 a $3,200; el subcontrato S-1, «Fierro» en el 2 a $15,000 (los
# fixtures `d1` y `s1` de `conftest.py`).

FIERRO = "MURO N1 › Fierro"
MOLDE = "MURO N1 › Molde"
COLADO = "MURO N1 › Colado"
ESCALERAS = "Escaleras"

# Los recursos de Opus: (id, clave, descripción, unidad, tipo, costo). El fierrero y el moldeador
# van con FSR 1.5: su costo es 1.5 veces su salario base.
_VARILLA = (811, "MAT-VARILLA-F", "Varilla", "kg", 1, "25")
_TRIPLAY = (812, "MAT-TRIPLAY-M", "Triplay", "hoja", 1, "500")
_CONCRETO = (813, "MAT-CONCRETO-C", "Concreto", "m3", 1, "2000")
_FIERRERO = (821, "MO-FIERRERO", "Fierrero", "jor", 2, "450")
_MOLDEADOR = (822, "MO-MOLDEADOR", "Moldeador", "jor", 2, "150")
_HERRAMIENTA = (831, "HE-MO", "Herramienta de mano", "(%)mo", 2, "0")
_SALARIOS = {821: "300", 822: "100"}
# Cada concepto: (recurso, clave, unidad, [(insumo, cantidad, importe) por unidad]). Por m2 de
# fierro: 4 kg de varilla ($100), 0.1 jornales de fierrero ($45; $30 a salario base) y la
# herramienta, 3 % de esa mano de obra ($1.35). Por m2 de molde: 0.01 jornales de moldeador
# ($1.50; $1 a salario base) y 0.001 hojas de triplay ($0.50).
_CONCEPTOS = {
    "Fierro": (
        801,
        "C-FIERRO",
        "m2",
        [(_VARILLA, "4", "100"), (_FIERRERO, "0.1", "45"), (_HERRAMIENTA, "0.03", "1.35")],
    ),
    "Molde": (802, "C-MOLDE", "m2", [(_MOLDEADOR, "0.01", "1.5"), (_TRIPLAY, "0.001", "0.5")]),
    "Colado": (803, "C-COLADO", "m3", [(_CONCRETO, "1", "2000")]),
    "Escalón": (804, "C-ESCALON", "pza", [(_VARILLA, "2", "50")]),
}
# Las cantidades de cada concepto por edificio.
_M2_DE_FIERRO = {1: Decimal("100"), 2: Decimal("100"), 3: Decimal("120"), 4: Decimal("100")}
M2_DE_MOLDE = Decimal("1200")
_M3_DE_COLADO = Decimal("2")
_ESCALONES = Decimal("10")


def _muro(edificio: int) -> int:
    """El ID de Opus del «MURO N1» del Edificio `edificio`."""
    return 1000 * edificio + 100


def _precio(nombre: str) -> Decimal:
    _, _, _, lineas = _CONCEPTOS[nombre]
    return sum((Decimal(importe) for _, _, importe in lineas), Decimal(0))


def _concepto(rid: int, padre: int, indice: int, nombre: str, cantidad) -> dict:
    recurso = _CONCEPTOS[nombre][0]
    return {
        **concepto_sintetico(rid, padre, indice, 4, recurso, cantidad, _precio(nombre)),
        "Descripcion": nombre,
    }


def muro_n1_y_escaleras(
    edificios=(1, 2, 3), *, molde_en_el_3=M2_DE_MOLDE, muro_del_2_en_el_3: bool = False
) -> bytes:
    """El archivo de Opus del caso base: «Entrega de Edificio n» (renglón 1000·n) con «MURO N1»
    (+100) y en él «Fierro» (+101), «Molde» (+102) y «Colado» (+103), y «Escaleras» (+200) con un
    escalón (+201). `molde_en_el_3`: los m2 de molde del Edificio 3. `muro_del_2_en_el_3`: el
    «MURO N1» del Edificio 2 pasa, con sus conceptos, al final del Edificio 3, que conserva el
    suyo."""
    raiz, catalogo, vertical, *_ = opus_sintetico.renglones()
    renglones = [raiz, catalogo, vertical]
    for n in edificios:
        lote, muro = 1000 * n, _muro(n)
        en_el_muro = {
            "Fierro": _M2_DE_FIERRO[n],
            "Molde": molde_en_el_3 if n == 3 else M2_DE_MOLDE,
            "Colado": _M3_DE_COLADO,
        }
        renglones += [
            agrupador_sintetico(
                lote, vertical["RenglonDePresupuestoId"], n, 2, f"Entrega de Edificio {n}"
            ),
            agrupador_sintetico(muro, lote, 1, 3, "MURO N1"),
            *(
                _concepto(muro + i, muro, i, nombre, cantidad)
                for i, (nombre, cantidad) in enumerate(en_el_muro.items(), start=1)
            ),
            agrupador_sintetico(lote + 200, lote, 2, 3, "Escaleras"),
            _concepto(lote + 201, lote + 200, 1, "Escalón", _ESCALONES),
        ]
    if muro_del_2_en_el_3:
        movido = next(r for r in renglones if r["RenglonDePresupuestoId"] == _muro(2))
        movido.update(RenglonPadreId=3000, Indice=3)
    renglones = con_totales(renglones)
    insumos, componentes = {}, []
    for rid, _, _, lineas in _CONCEPTOS.values():
        for insumo, cantidad, importe in lineas:
            insumos[insumo[0]] = insumo
            componentes.append(opus_sintetico.linea(rid, insumo[0], cantidad, importe))
    recursos = [
        opus_sintetico.recurso(rid, clave, nombre, unidad, 7, _precio(nombre), 2)
        for nombre, (rid, clave, unidad, _) in _CONCEPTOS.items()
    ] + [opus_sintetico.recurso(*insumo) for insumo in insumos.values()]
    total = next(r["Total"] for r in renglones if r["RenglonPadreId"] is None)
    return archivo_sintetico(
        renglones=renglones,
        recursos=recursos,
        componentes=componentes,
        proyecto={**opus_sintetico.tablas().proyecto, "ImporteTotal": total},
        mano_de_obra=[
            {"RecursoId": rid, "SalarioBase": Decimal(base), "FactorDeSalarioReal": Decimal("1.5")}
            for rid, base in _SALARIOS.items()
        ],
    )


def publicar_muro_n1(obra, control, edificios=(1, 2, 3), **cambios) -> dict[str, vigente.Posicion]:
    """Publica en la obra `muro_n1_y_escaleras(edificios, **cambios)` con lotes en el nivel 2,
    elige en el primer edificio «Fierro», «Molde» y «Colado» y la partida «Escaleras», y devuelve
    las posiciones por nombre."""
    presupuesto = publicar_sintetico(
        obra, muro_n1_y_escaleras(edificios, **cambios), nivel_de_lotificacion=2
    ).presupuesto
    primero = 1000 * edificios[0]
    elegidos = [_muro(edificios[0]) + i for i in (1, 2, 3)] + [primero + 200]
    partidas.elegir(control, presupuesto, [renglon_de_opus(presupuesto, i) for i in elegidos])
    return {p.nombre: p for p in vigente.posiciones(presupuesto)}
