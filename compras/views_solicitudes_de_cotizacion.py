"""Pantalla de la solicitud de cotización: el PDF que compras arma, junto a las cotizaciones de
la obra, para pedir precio a los proveedores.

La abre quien abre los pedidos (`compras.acceso.PEDIDOS`) y la arma quien los edita; quien solo
la abre ve lo por cotizar sin formulario. Sus renglones son lo por cotizar del comparativo de la
obra; cada insumo, con el selector de unidad y «Otra unidad…» de las capturas (y la ventana, para
quien da de alta unidades). No se guarda nada, tampoco la unidad por omisión: al enviarla responde
con el PDF como descarga.
"""

from django.http import HttpResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.utils.text import slugify

from almacen import otra_unidad, unidades
from compras import comparativo, proveedores
from compras import pdf as pdf_de_compras
from compras.acceso import PEDIDOS
from compras.forms_solicitudes_de_cotizacion import FormularioDeSolicitudDeCotizacion
from compras.models import Empresa
from obras.models import Obra


def solicitud_de_cotizacion(request, obra_pk):
    obra = get_object_or_404(Obra, pk=obra_pk)
    edita = PEDIDOS.exigir(request.user, obra, envia=request.method == "POST")
    empresa = _empresa_unica()
    pendientes = comparativo.por_cotizar(obra)
    form = FormularioDeSolicitudDeCotizacion(
        request.POST or None,
        proveedores=proveedores.todos(),
        pendientes=pendientes,
        unidades_por_insumo=unidades.por_insumo(
            [c.item for c in pendientes if not c.es_de_la_bolsa]
        ),
        initial={
            "empresa": empresa.pk if empresa else None,
            "uso_del_cfdi": empresa.uso_del_cfdi if empresa else "",
            "lugar_de_entrega": obra.domicilio or obra.nombre,
            "contacto": _contacto(request.user),
        },
    )
    if request.method == "POST" and form.is_valid():
        try:
            return _descarga(obra, form)
        except pdf_de_compras.PdfRechazado as error:
            form.add_error(None, str(error))
    # «Otra unidad…», en el formulario: solo para quien lo arma.
    renglones = form.renglones(otra_unidad.enlaces(request, form.insumos()) if edita else None)
    contexto = {
        "obra": obra,
        "edita": edita,
        "form": form,
        "renglones": renglones,
        "con_la_ventana": any(r.otra_unidad for r in renglones),
        "sin_empresas": not Empresa.objects.exists(),
    }
    return render(request, "compras/solicitud_de_cotizacion.html", contexto)


def _descarga(obra, form) -> HttpResponse:
    datos = form.cleaned_data
    empresa, proveedor = datos["empresa"], datos["proveedor"]
    hoy = timezone.localdate()
    solicitud_de_cotizacion = pdf_de_compras.SolicitudDeCotizacion(
        empresa=pdf_de_compras.Membrete.de(empresa),
        obra=obra.nombre,
        fecha=hoy,
        renglones=form.por_cotizar(),
        lugar_de_entrega=datos["lugar_de_entrega"],
        fecha_limite=datos["fecha_limite"],
        contacto=datos["contacto"],
        proveedor=proveedor.nombre if proveedor else "",
        condiciones=datos["condiciones"],
        uso_del_cfdi=datos["uso_del_cfdi"],
    )
    partes = ["solicitud-de-cotizacion", slugify(obra.nombre)]
    if proveedor:
        partes.append(slugify(proveedor.nombre))
    nombre = "-".join([p for p in partes if p] + [hoy.isoformat()])
    respuesta = HttpResponse(
        pdf_de_compras.de_la_solicitud_de_cotizacion(solicitud_de_cotizacion),
        content_type="application/pdf",
    )
    respuesta["Content-Disposition"] = f'attachment; filename="{nombre}.pdf"'
    return respuesta


def _empresa_unica() -> Empresa | None:
    """La única empresa si es una. El proveedor no la propone, a diferencia del pedido
    (`pedidos.empresa_propuesta`): una empresa que cambia sola puede confundir."""
    empresas = list(Empresa.objects.all()[:2])
    return empresas[0] if len(empresas) == 1 else None


def _contacto(usuario) -> str:
    return "\n".join(
        p for p in (usuario.get_full_name() or usuario.get_username(), usuario.email) if p
    )
