"""Empresas del grupo: las razones sociales a cuyo nombre se emiten los pedidos.

    dar_de_alta(quien, nombre, *, clave, rfc, domicilio="", uso_del_cfdi="") -> Empresa
    cambiar(quien, empresa, nombre, *, clave, rfc, domicilio="", uso_del_cfdi=None)
                                               # sin uso_del_cfdi, conserva el habitual
    todas() -> QuerySet[Empresa]               # por nombre

    prefijo_del_logo(empresa) -> str           # para `archivos.subida(..., formato=LOGOS)`
    poner_logo(quien, empresa, ficha)          # pone o cambia el logo
    quitar_logo(quien, empresa)

    prefijo_de_la_firma(empresa) -> str        # para `archivos.subida(..., formato=FIRMAS)`
    guardar_firma(quien, empresa, *, cargo, nombre="", ficha="")
    quitar_firma(quien, empresa)
    bloquear(empresa) -> Empresa               # su candado, releída

Las da de alta y cambia el administrador (la vista pide `ADMINISTRAR_EMPRESAS`); cada cambio
queda en el historial. Nombre y clave son únicos sin distinguir mayúsculas. Cambiar la clave
cambia cómo se ven los folios ya emitidos, pero no sus números. El RFC es obligatorio y único:
es el que la reconoce como receptora de una factura; se guarda en mayúsculas y sin espacios, con
la forma del SAT. Mientras tenga comprobantes, su RFC no se cambia: el comprobante no guarda el
RFC receptor con que llegó, y su estatus se consulta al SAT con el de la empresa. El
uso habitual del CFDI es opcional: una clave de `UsoDelCfdi`, o vacío.

El logo se sube directo al bucket (`archivos`, con la ficha de su prefijo: la de una empresa no
sirve para otra) y, al guardarlo, el servidor lo abre: rechaza lo que no sea un PNG o un JPEG
legible y guarda una copia reducida a su caja (`compras.imagenes`), que es la que imprimen los
PDF. No hay historial de imágenes aparte: en el bucket nada se sobrescribe.

La firma de autorización es igual: su imagen (reducida a su caja), el cargo de quien firma
(obligatorio) y su nombre (opcional: puede ir solo el cargo). Guardarla sin imagen nueva
conserva la que tenía; una firma nueva la necesita. Cada pedido la toma al emitirse
(`pedidos`), bajo el candado de la empresa que la emisión toma para el folio (ADR 0010):
guardarla o quitarla toma el mismo candado, así que una emisión y un cambio de firma no se
cruzan, y cambiarla no toca los pedidos ya emitidos.
"""

from django.db import transaction
from django.db.models import QuerySet

import archivos
from compras import imagenes
from compras import rfc as rfc_
from compras.models import Empresa, UsoDelCfdi
from cuentas import historial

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
    datos = _validar(nombre, clave, rfc, domicilio, uso_del_cfdi)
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
) -> None:
    """Sin `uso_del_cfdi` (None) conserva el uso habitual; "" lo quita."""
    uso_anterior = empresa.uso_del_cfdi
    if uso_del_cfdi is None:
        uso_del_cfdi = uso_anterior
    datos = _validar(nombre, clave, rfc, domicilio, uso_del_cfdi, salvo=empresa)
    if datos["rfc"] != empresa.rfc:
        _rechazar_con_comprobantes(empresa)
    for campo, valor in datos.items():
        setattr(empresa, campo, valor)
    empresa.save(update_fields=list(datos))
    descripcion = f"Cambió la empresa «{empresa}» ({empresa.clave})."
    if empresa.uso_del_cfdi != uso_anterior:
        descripcion += (
            f" Uso habitual del CFDI: {empresa.get_uso_del_cfdi_display()}."
            if empresa.uso_del_cfdi
            else " Quedó sin uso habitual del CFDI."
        )
    historial.registrar(quien, descripcion)


def todas() -> QuerySet[Empresa]:
    return Empresa.objects.order_by("nombre", "pk")


def prefijo_del_logo(empresa: Empresa) -> str:
    """La ficha de la subida solo sirve para el logo de esta empresa."""
    return f"empresas/empresa-{empresa.pk}/logo/"


@transaction.atomic
def poner_logo(quien, empresa: Empresa, ficha: str) -> None:
    que = "Cambió" if empresa.logo else "Puso"
    empresa.logo = _guardar_copia_reducida(
        ficha, prefijo_del_logo(empresa), LOGOS, imagenes.CAJA_DEL_LOGO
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


def prefijo_de_la_firma(empresa: Empresa) -> str:
    """La ficha de la subida solo sirve para la firma de esta empresa (no la del logo)."""
    return f"empresas/empresa-{empresa.pk}/firma/"


@transaction.atomic
def guardar_firma(
    quien, empresa: Empresa, *, cargo: str, nombre: str = "", ficha: str = ""
) -> None:
    cargo, nombre = " ".join((cargo or "").split()), " ".join((nombre or "").split())
    if not cargo:
        raise EmpresaRechazada("Escribe el cargo de quien firma.")
    imagen = (
        _guardar_copia_reducida(
            ficha, prefijo_de_la_firma(empresa), archivos.FIRMAS, imagenes.CAJA_DE_LA_FIRMA
        )
        if ficha
        else ""
    )
    actual = bloquear(empresa)
    if not imagen and not actual.firma:
        raise EmpresaRechazada("Sube la imagen de la firma.")
    if not actual.firma:
        que = "Puso la firma de autorización"
    else:
        que = "Cambió la firma de autorización" + (" con otra imagen" if imagen else "")
    empresa.firma = imagen or actual.firma
    empresa.cargo_de_la_firma, empresa.nombre_de_la_firma = cargo, nombre
    empresa.save(update_fields=["firma", "cargo_de_la_firma", "nombre_de_la_firma"])
    quien_firma = f"{cargo}, {nombre}" if nombre else cargo
    historial.registrar(quien, f"{que} de la empresa «{empresa}»: {quien_firma}.")


@transaction.atomic
def quitar_firma(quien, empresa: Empresa) -> None:
    if not bloquear(empresa).firma:
        return
    empresa.firma = empresa.cargo_de_la_firma = empresa.nombre_de_la_firma = ""
    empresa.save(update_fields=["firma", "cargo_de_la_firma", "nombre_de_la_firma"])
    historial.registrar(quien, f"Quitó la firma de autorización de la empresa «{empresa}».")


def bloquear(empresa: Empresa) -> Empresa:
    """Toma el candado de la empresa (dentro de la transacción de quien la opera) y la devuelve
    releída: el de sus folios y su firma de autorización."""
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


def _guardar_copia_reducida(ficha: str, prefijo: str, formato: archivos.Formato, caja) -> str:
    """Confirma la subida de esa ficha, abre la imagen y guarda su copia reducida a `caja`;
    devuelve la clave de la copia."""
    try:
        subida = archivos.confirmar(ficha, prefijo, formato=formato)
        copia, tipo = imagenes.reducida(archivos.leer(subida), caja)
        return archivos.guardar(prefijo, copia, tipo)
    except archivos.ArchivoRechazado as rechazo:
        raise EmpresaRechazada(str(rechazo)) from rechazo
    except imagenes.ImagenIlegible:
        raise EmpresaRechazada(
            f"{formato.sujeto} no se puede leer: {formato.de_nuevo} como imagen PNG o JPEG."
        ) from None


def _validar(nombre, clave, rfc, domicilio, uso_del_cfdi, *, salvo: Empresa | None = None) -> dict:
    nombre = " ".join((nombre or "").split())
    clave = (clave or "").strip().upper()
    rfc = rfc_.limpio(rfc)
    uso_del_cfdi = (uso_del_cfdi or "").strip().upper()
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
    return {
        "nombre": nombre,
        "clave": clave,
        "rfc": rfc,
        "domicilio": (domicilio or "").strip(),
        "uso_del_cfdi": uso_del_cfdi,
    }
