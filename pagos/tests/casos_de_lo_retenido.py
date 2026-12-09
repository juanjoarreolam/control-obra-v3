"""Los datos de los casos de lo retenido en Pagos (#43): dos obras, dos empresas y un contrato
sin empresa.

| Obra     | Contrato | Contratista        | Empresa     | Retenciones                          |
|----------|----------|--------------------|-------------|--------------------------------------|
| Arboleda | C-1      | Eléctricos Sur     | Robledo     | «Fondo de garantía»: retenido        |
|          |          |                    |             | $3,000.00 y devuelto $1,000.00       |
| Cumbres  | C-2      | Eléctricos Sur     | CIMA        | «Fondo de garantía»: retenido        |
|          |          |                    |             | $1,500.00                            |
| Cumbres  | C-1      | Albañilería Centro | sin empresa | «Fondo de garantía»: retenido        |
|          |          |                    |             | $400.00; «Vicios ocultos»: $200.00   |

El destajo de Albañilería Centro es el «D-1» del ticket: los folios de los contratos con
contratista son `C-n` por obra, sea subcontrato o destajo, así que en Cumbres es el C-1 y el de
Eléctricos Sur, el C-2. Lo retenido es el de la fecha de alta; lo devuelto del C-1 de Arboleda va
en su estimación 1, autorizada, hecha directo en la base sin retenciones propias
(`autorizada_a_mano`). El contrato sin empresa es de antes de Pagos: se da de alta con la suya y
se le quita en la base, como lo dejó la migración.

Quién ve qué: contabilidad, dirección y control de obra, con su rol de serie en las dos obras;
«repartido», con «Ver pagos» en las dos y ver costos solo en Arboleda; y «ve-contratos», con
«Ver contratos con contratistas» y ver costos en las dos, sin «Ver pagos» ni «Registrar pagos».
"""

from decimal import Decimal as D

from cuentas.acciones import Accion
from obras.tests.utiles import asignar, con_rol, crear_administrador, crear_obra, crear_usuario
from presupuesto import vigente
from presupuesto.tests.utiles import prototipo_de_cuatro_niveles
from subcontratos.contratos import RetencionDelAlta
from subcontratos.models import ContratoConContratista
from subcontratos.tests.utiles import (
    CIMA,
    FONDO,
    ROBLEDO,
    VICIOS,
    autorizada_a_mano,
    autorizado,
    con_alcance,
    contrato,
    devolucion_en_la_base,
    empresa,
)

ELECTRICOS = "Eléctricos Sur"
ALBANILERIA = "Albañilería Centro"
PINTORES = "Pintores del Centro"


class Casos:
    """Arboleda y Cumbres con los contratos de la tabla de arriba, autorizados, y los usuarios de
    los casos."""

    def __init__(self):
        self.admin = crear_administrador()
        self.arboleda = crear_obra("Arboleda")
        self.cumbres = crear_obra("Cumbres")
        self.robledo, self.cima = empresa(ROBLEDO), empresa(CIMA)
        self._usuarios()
        self.muros = {obra: self._muros(obra) for obra in (self.arboleda, self.cumbres)}
        self.c1 = self._autorizado(
            self.arboleda, ELECTRICOS, self.robledo, [RetencionDelAlta(FONDO, D("5"), D("3000"))]
        )
        self._devolver(self.c1, FONDO, "1000")
        self.d1 = self._autorizado(
            self.cumbres,
            ALBANILERIA,
            self.robledo,
            [RetencionDelAlta(FONDO, D("5"), D("400")), RetencionDelAlta(VICIOS, D("2"), D("200"))],
            tipo="destajo",
            muro="Muro N1",
        )
        ContratoConContratista.objects.filter(pk=self.d1.pk).update(empresa=None)
        self.d1.refresh_from_db()
        self.c2 = self._autorizado(
            self.cumbres, ELECTRICOS, self.cima, [RetencionDelAlta(FONDO, D("5"), D("1500"))]
        )
        assert (self.c1.folio, self.d1.folio, self.c2.folio) == ("C-1", "C-1", "C-2")

    def devuelto_de_mas(self) -> ContratoConContratista:
        """Un contrato de Arboleda, de Pintores del Centro con Robledo, al que se le devolvieron
        $300.00 de «Fondo de garantía» sin tener nada retenido (`devolucion_en_la_base`).

        Lleva además «Vicios ocultos» con $200.00 retenidos a la fecha de alta, y Pintores del
        Centro tiene en Arboleda otro contrato con $150.00 de «Fondo de garantía»: al contrato le
        quedan $200.00 por devolver y al contratista, $350.00. Con lo retenido menos lo devuelto
        sin bajar de cero (un piso que no es el de cada retención) saldrían $0.00 en el contrato,
        $50.00 en el contratista, $2,050.00 en Arboleda y $4,150.00 en el general."""
        de_mas = self._autorizado(
            self.arboleda,
            PINTORES,
            self.robledo,
            [RetencionDelAlta(FONDO, D("0")), RetencionDelAlta(VICIOS, D("2"), D("200"))],
            muro="Muro N1",
        )
        self._devolver(de_mas, FONDO, "300")
        self.con_el_fondo(self.robledo, "150", muro="Muro N2")
        return de_mas

    def devuelto_justo(self) -> ContratoConContratista:
        """Un contrato de Arboleda (`con_el_fondo`) con $250.00 de «Fondo de garantía» retenidos a
        su fecha de alta y una estimación que le devuelve los $250.00: lo retenido, justo."""
        justo = self.con_el_fondo(self.robledo, "250", muro="Muro N1")
        self._devolver(justo, FONDO, "250")
        return justo

    def con_el_fondo(
        self, a_nombre_de, retenido_al_alta: str, *, muro: str
    ) -> ContratoConContratista:
        """Un subcontrato de Pintores del Centro en Arboleda a nombre de `a_nombre_de`,
        autorizado y sin estimaciones, con «Fondo de garantía» de 5 % y `retenido_al_alta`
        retenido a su fecha de alta, y «`muro`» del Edificio 1 en su alcance."""
        return self._autorizado(
            self.arboleda,
            PINTORES,
            a_nombre_de,
            [RetencionDelAlta(FONDO, D("5"), D(retenido_al_alta))],
            muro=muro,
        )

    def _usuarios(self) -> None:
        self.control = crear_usuario("control")
        self.direccion = crear_usuario("direccion")
        self.contabilidad = crear_usuario("contabilidad")
        for obra in (self.arboleda, self.cumbres):
            asignar(self.control, "control-de-obra", obra)
            asignar(self.direccion, "direccion", obra)
            asignar(self.contabilidad, "contabilidad", obra)
        self.repartido = con_rol(self.admin, crear_usuario("repartido"), None, Accion.VER_PAGOS)
        con_rol(self.admin, self.repartido, self.arboleda, Accion.VER_COSTOS)
        self.ve_contratos = con_rol(
            self.admin,
            crear_usuario("ve-contratos"),
            None,
            Accion.VER_SUBCONTRATOS,
            Accion.VER_COSTOS,
        )

    def _muros(self, obra) -> dict:
        presupuesto = prototipo_de_cuatro_niveles(obra, self.control, edificios=1)
        return {p.nombre: p for p in vigente.posiciones(presupuesto)}

    def _autorizado(
        self, obra, de: str, a_nombre_de, retenciones, *, tipo="subcontrato", muro="Muro PB"
    ) -> ContratoConContratista:
        """El contrato de `de` en la obra, con `retenciones` y «`muro`» del Edificio 1 en su
        alcance, autorizado por dirección."""
        nuevo = contrato(
            obra, self.control, de, tipo=tipo, empresa=a_nombre_de, retenciones=retenciones
        )
        con_alcance(nuevo, self.muros[obra][muro], D("10000"), 1)
        return autorizado(nuevo, self.control, self.direccion)

    def _devolver(self, elegido, nombre: str, monto: str) -> None:
        """Su siguiente estimación, autorizada, devuelve `monto` de su retención `nombre`."""
        numero = elegido.estimaciones.count() + 1
        estimacion = autorizada_a_mano(elegido, self.control, numero, monto)
        devolucion_en_la_base(estimacion, nombre, monto)
