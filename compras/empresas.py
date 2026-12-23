"""Empresas del grupo: las razones sociales a cuyo nombre se emiten los pedidos.

    dar_de_alta(quien, nombre, *, clave, rfc, domicilio="", uso_del_cfdi="") -> Empresa
    cambiar(quien, empresa, nombre, *, clave, rfc, domicilio="", uso_del_cfdi=None, mostrado=None)
                                               # sin uso_del_cfdi, conserva el habitual; con lo
                                               # `mostrado` en la pantalla, guarda solo lo que
                                               # se cambió en ella (`cuentas.lo_mostrado`)
    todas() -> QuerySet[Empresa]               # por nombre

    prefijo_del_logo(empresa) -> str           # para `archivos.subida(..., formato=LOGOS)`
    poner_logo(quien, empresa, ficha)          # pone o cambia el logo
    quitar_logo(quien, empresa)

    bloquear(empresa) -> Empresa               # su candado, releída

Las da de alta y cambia el administrador (la vista pide `ADMINISTRAR_EMPRESAS`); cada cambio
queda en el historial, con lo que decía antes. Nombre y clave son únicos sin distinguir
mayúsculas. Cambiar la clave cambia cómo se ven los folios ya emitidos, pero no sus números. El
RFC es obligatorio y único: es el que la reconoce como receptora de una factura; se guarda en
mayúsculas y sin espacios, con la forma del SAT. Mientras tenga comprobantes, su RFC no se
cambia: el comprobante no guarda el RFC receptor con que llegó, y su estatus se consulta al SAT con
el de la empresa. El uso habitual del CFDI es opcional: una clave de `UsoDelCfdi`, o vacío.

El logo se sube directo al bucket (`archivos`, con la ficha de su prefijo: la de una empresa no
sirve para otra) y, al guardarlo, el servidor lo abre: rechaza lo que no sea un PNG o un JPEG
legible y guarda una copia reducida a su caja (`compras.imagenes`), que es la que imprimen los
PDF. No hay historial de imágenes aparte: en el bucket nada se sobrescribe.

La empresa no tiene firma de autorización: es de la obra (`compras.firmas_de_autorizacion`).
Su candado (`bloquear`) lo toman la emisión de un pedido, para sus folios, y `cambiar`, para
comparar con lo que la empresa dice en ese momento (ADR 0010).
"""

from django.db import transaction
from django.db.models import QuerySet

import archivos
from compras import imagenes
from compras import rfc as rfc_
from compras.models import Empresa, UsoDelCfdi
from cuentas import historial
from cuentas.historial import Dato
from cuentas.lo_mostrado import lo_que_queda

# El formato propio del logo: el mismo que hoy tiene `archivos.FIRMAS`, pero aparte, para que
# relajar el de las firmas no relaje el del logo.
LOGOS = archivos.Formato(
    {"image/png": "png", "image/jpeg": "jpg"},
    2 * archivos.MEGA,
    "El logo se sube como imagen PNG o JPEG.",
    "El logo",
    "válido",
    "vuelve a subirlo",
)


class EmpresaRechazada(Exception):
    """El mensaje es para quien lo intentó; `campo`, el dato que lo causó si es el RFC."""

    def __init__(self, mensaje: str, *, campo: str | None = None):
        super().__init__(mensaje)
        self.campo = campo


@transaction.atomic
def dar_de_alta(
    quien, nombre: str, *, clave: str, rfc: str, domicilio: str = "", uso_del_cfdi: str = ""
) -> Empresa:
    datos = _limpios(nombre, clave, rfc, domicilio, uso_del_cfdi)
    _validar(datos)
    empresa = Empresa.objects.create(**datos)
    con_uso = ""
    if empresa.uso_del_cfdi:
        con_uso = f", con uso habitual del CFDI {empresa.get_uso_del_cfdi_display()}"
    historial.registrar(quien, f"Dio de alta la empresa «{empresa}» ({empresa.clave}){con_uso}.")
    return empresa


@transaction.atomic
def cambiar(
    quien,
    empresa: Empresa,
    nombre: str,
    *,
    clave: str,
    rfc: str,
    domicilio: str = "",
    uso_del_cfdi: str | None = None,
    mostrado: dict | None = None,
) -> None:
    """Sin `uso_del_cfdi` (None) conserva el uso habitual; "" lo quita. Toma la empresa y compara
    con lo que dice en ese momento: `lo_mostrado.Cambiaron`, sin cambiar nada, si otro cambió lo
    mismo que quien envía la pantalla. Sin cambios no deja renglón en el historial."""
    tomada = bloquear(empresa)
    if uso_del_cfdi is None:
        uso_del_cfdi = tomada.uso_del_cfdi
    enviado = _limpios(nombre, clave, rfc, domicilio, uso_del_cfdi)
    datos = lo_que_queda(mostrado, enviado, {campo: getattr(tomada, campo) for campo in enviado})
    _validar(datos, salvo=tomada)
    if datos["rfc"] != tomada.rfc:
        _rechazar_con_comprobantes(tomada)
    for campo, valor in datos.items():
        setattr(empresa, campo, valor)
    empresa.save(update_fields=list(datos))
    historial.registrar_cambio(
        quien,
        f"Cambió la empresa «{tomada}» ({tomada.clave})",
        _para_el_historial(tomada),
        _para_el_historial(empresa),
        detalle={"empresa": empresa.pk},
    )


def _para_el_historial(empresa: Empresa) -> dict[str, Dato]:
    return {
        "nombre": Dato("nombre", empresa.nombre),
        "clave": Dato("clave", empresa.clave),
        "rfc": Dato("RFC", empresa.rfc),
        "domicilio": Dato("domicilio", empresa.domicilio),
        "uso_del_cfdi": Dato("uso habitual del CFDI", empresa.get_uso_del_cfdi_display()),
    }


def todas() -> QuerySet[Empresa]:
    return Empresa.objects.order_by("nombre", "pk")


def prefijo_del_logo(empresa: Empresa) -> str:
    """La ficha de la subida solo sirve para el logo de esta empresa."""
    return f"empresas/empresa-{empresa.pk}/logo/"


@transaction.atomic
def poner_logo(quien, empresa: Empresa, ficha: str) -> None:
    que = "Cambió" if empresa.logo else "Puso"
    empresa.logo = imagenes.guardar_reducida(
        ficha, prefijo_del_logo(empresa), LOGOS, imagenes.CAJA_DEL_LOGO, rechazo=EmpresaRechazada
    )
    empresa.save(update_fields=["logo"])
    historial.registrar(quien, f"{que} el logo de la empresa «{empresa}».")


@transaction.atomic
def quitar_logo(quien, empresa: Empresa) -> None:
    if not empresa.logo:
        return
    empresa.logo = ""
    empresa.save(update_fields=["logo"])
    historial.registrar(quien, f"Quitó el logo de la empresa «{empresa}».")


def bloquear(empresa: Empresa) -> Empresa:
    """Toma el candado de la empresa (dentro de la transacción de quien la opera) y la devuelve
    releída."""
    return Empresa.objects.select_for_update(of=("self",)).get(pk=empresa.pk)


def _rechazar_con_comprobantes(empresa: Empresa) -> None:
    """`EmpresaRechazada` si `empresa` tiene algún comprobante, del tipo y en la situación que
    sea: el comprobante no guarda el RFC receptor con que llegó, y su estatus se consulta al SAT
    con el que la empresa tenga ese día."""
    cuantos = empresa.comprobantes.count()
    if cuantos:
        los_comprobantes = "1 comprobante" if cuantos == 1 else f"{cuantos} comprobantes"
        raise EmpresaRechazada(
            f"La empresa «{empresa}» tiene {los_comprobantes}: su RFC no se cambia. "
            "Da de alta otra empresa para el RFC nuevo.",
            campo="rfc",
        )


def _limpios(nombre, clave, rfc, domicilio, uso_del_cfdi) -> dict[str, str]:
    """Los datos de la empresa como se guardan."""
    return {
        "nombre": " ".join((nombre or "").split()),
        "clave": (clave or "").strip().upper(),
        "rfc": rfc_.limpio(rfc),
        "domicilio": (domicilio or "").strip(),
        "uso_del_cfdi": (uso_del_cfdi or "").strip().upper(),
    }


def _validar(datos: dict[str, str], *, salvo: Empresa | None = None) -> None:
    """`EmpresaRechazada` si los `datos`, ya limpios, no se pueden guardar."""
    nombre, clave, rfc = datos["nombre"], datos["clave"], datos["rfc"]
    uso_del_cfdi = datos["uso_del_cfdi"]
    if uso_del_cfdi and uso_del_cfdi not in UsoDelCfdi.values:
        raise EmpresaRechazada(f"«{uso_del_cfdi}» no es un uso del CFDI del catálogo del SAT.")
    if not nombre:
        raise EmpresaRechazada("Escribe la razón social.")
    if not clave:
        raise EmpresaRechazada("Escribe la clave de los folios.")
    if not rfc:
        raise EmpresaRechazada("Escribe el RFC de la empresa.", campo="rfc")
    if not rfc_.tiene_la_forma(rfc):
        raise EmpresaRechazada(rfc_.SIN_LA_FORMA.format(rfc), campo="rfc")
    otras = Empresa.objects.exclude(pk=salvo.pk) if salvo else Empresa.objects.all()
    if otras.filter(nombre__iexact=nombre).exists():
        raise EmpresaRechazada(f"La empresa «{nombre}» ya existe.")
    if otras.filter(clave__iexact=clave).exists():
        raise EmpresaRechazada(f"La clave «{clave}» ya es de otra empresa.")
    otra = otras.filter(rfc=rfc).first()
    if otra is not None:
        raise EmpresaRechazada(f"El RFC {rfc} ya es de la empresa «{otra}».", campo="rfc")
