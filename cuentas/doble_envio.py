"""El registro común de formularios ya enviados: el único dueño del doble envío (ADR 0032).

    ConToken                                   # el formulario con su campo oculto `token`
    Formulario(clase, de)                      # «el formulario»: su clase y su documento u obra
    preguntar(token, *formularios) -> YaSeEnvio | Caduco | None   # ¿este formulario ya se envió?
    apartar(token, formulario, quien)          # al empezar a registrar, en la transacción
    anotar(token, registrado)                  # lo registrado (un pk), antes de cerrar
    avisar(request, resto)                     # el mensaje del segundo envío, informativo
    YaSeEnvio                                  # ya se envió: .formulario y .registrado
    Caduco                                     # el token lo apartó otro formulario
    CADUCO                                     # «El formulario caducó: vuelve a abrirlo.»
    leido(token) -> UUID | None                # lo que llegó en el campo, si es un token

No es el lector del entero que manda el navegador (`cuentas.enviados`).

Cada formulario protegido lleva un **token** que nace distinto cada vez que se abre (`ConToken`) y
no caduca por tiempo. **El formulario** es una clase de formulario más el documento o la obra de
su pantalla (`Formulario`): los pagos del pedido 7 y los del pedido 8 son dos formularios; los
pagos del pedido 7 y Recibir del pedido 7, también. Cada pantalla da su clase y su documento u
obra como datos: el registro no lleva una lista de clases, así que proteger un formulario nuevo no
lo cambia ni pide migración.

Por cada token ya enviado el registro guarda (`cuentas.models.FormularioEnviado`) el formulario
que lo apartó, lo que registró su primer envío cuando el destino del segundo depende de ello (el
pk del documento al que lleva, o nada), quién lo mandó y cuándo. Son datos sueltos: no liga con
llaves a modelos de otras apps, ni guarda la dirección a la que lleva, que arma cada pantalla. No
se limpia ni tiene pantalla.

**La pregunta** contesta una de tres cosas: que no (`None`, también sin token o con uno
ilegible: «caducó» lo dice el formulario al validar); que sí, con el formulario que lo apartó y lo
que registró (`YaSeEnvio`); o que lo apartó otro formulario (`Caduco`). Una pantalla puede
preguntar por más de una clase a la vez.

**Apartar** el token es lo primero que hace la operación dentro de su transacción (justo después
del candado de su documento, si lo tiene). Sin token no aparta nada y la operación sigue como
siempre (las siembras, las pruebas de la operación). Con token exige una transacción abierta: lo
apartado se deshace con la operación que se rechaza. Si este mismo formulario ya lo apartó, lanza
`YaSeEnvio`: la operación termina sin registrar nada. Si lo apartó otro, lanza `Caduco`. El
token es único en toda la base, así que dos envíos a la vez del mismo token no se cruzan: el
segundo espera a que el primero termine; si el primero registró, se entera de que ya se envió, y
si se rechazó, aparta y sigue como un envío normal. Ninguno de esos choques rompe la transacción
de quien aparta.

Las dos respuestas, «ya se envió» y «caducó», llegan de la operación a su pantalla de una sola
manera: `YaSeEnvio` y `Caduco`, las mismas que contesta la pregunta. La pantalla pone el mensaje
con `avisar` (el inicio común, «Ese formulario ya se había enviado: », y su nivel informativo; la
pantalla pone el resto y el destino, armado con `registrado`), y «caducó» entre los errores
generales del formulario.

**Los candados.** El registro no entra al orden global de candados (ADR 0010): un token solo lo
espera otro envío del mismo token; quien espera solo tiene tomado su documento, y quien lo apartó
ya no pide documentos. No hay ciclo, tampoco con un token mandado a mano a dos formularios.
"""

import uuid
from dataclasses import dataclass

from django import forms
from django.contrib import messages
from django.db import IntegrityError, transaction
from django.db.transaction import TransactionManagementError

from cuentas.models import FormularioEnviado

CADUCO = "El formulario caducó: vuelve a abrirlo."
YA_SE_HABIA_ENVIADO = "Ese formulario ya se había enviado: "


class ConToken(forms.Form):
    """Un formulario protegido: su campo oculto `token`, con un UUID nuevo cada vez que se abre
    (el nombre y el formato que ya pintaban el pedido nuevo y Devolver al proveedor). Sin él,
    vacío o ilegible, no valida: «caducó» queda entre los errores generales del formulario, tal
    cual, y no como error del campo oculto, al que Django le antepone «(Campo oculto token)» al
    pintar el formulario entero. La marca `data-token-del-registro` dice, a la guarda de las
    pantallas protegidas, que el campo es este."""

    token = forms.UUIDField(
        initial=uuid.uuid4,
        widget=forms.HiddenInput(attrs={"data-token-del-registro": True}),
        error_messages={"required": CADUCO, "invalid": CADUCO},
    )

    def _post_clean(self):
        super()._post_clean()
        for error in self._errors.pop("token", ()):
            self.add_error(None, error)


@dataclass(frozen=True)
class Formulario:
    """«El formulario»: su clase (la da su app como texto, p. ej. «pedido nuevo») y el pk del
    documento o de la obra de su pantalla."""

    clase: str
    de: int


class YaSeEnvio(Exception):
    """Este formulario ya se envió: la operación no registró nada. Su pantalla avisa (`avisar`)
    y lleva a donde llevó el primer envío, con lo que este anotó (`registrado`: un pk, o
    None)."""

    def __init__(self, formulario: Formulario, registrado: int | None):
        super().__init__(f"{YA_SE_HABIA_ENVIADO}{formulario.clase} de {formulario.de}")
        self.formulario = formulario
        self.registrado = registrado


class Caduco(Exception):
    """El token lo apartó otro formulario: para quien pregunta, el formulario caducó."""

    def __init__(self):
        super().__init__(CADUCO)


def leido(token) -> uuid.UUID | None:
    """El token de un envío (lo que llegó en su campo `token`, o None); None si no es un
    UUID."""
    if isinstance(token, uuid.UUID):
        return token
    try:
        return uuid.UUID(str(token))
    except ValueError:
        return None


def preguntar(token, *formularios: Formulario) -> YaSeEnvio | Caduco | None:
    """¿Ya se envió el formulario de `token`? `YaSeEnvio` si lo apartó uno de `formularios` (con
    cuál y lo que registró); `Caduco` si lo apartó otro; None si nadie, o si el token falta o no
    se lee."""
    if (leido_ := leido(token)) is None:
        return None
    enviado = FormularioEnviado.objects.filter(token=leido_).first()
    return None if enviado is None else _respuesta(enviado, formularios)


def apartar(token: uuid.UUID | None, formulario: Formulario, quien) -> None:
    """Aparta `token` para `formulario`, a nombre de `quien`, dentro de la transacción abierta
    de la operación. Sin token no aparta nada. Lanza `YaSeEnvio` si `formulario` ya lo apartó y
    `Caduco` si lo apartó otro; si otro envío del mismo token va a la mitad, espera a que
    termine. Fuera de una transacción, `TransactionManagementError`: es un error de
    programación."""
    if token is None:
        return
    if transaction.get_autocommit():
        raise TransactionManagementError(
            "Apartar un token pide la transacción abierta de la operación."
        )
    token = uuid.UUID(str(token))
    try:
        # Si otro envío con el mismo token va a la mitad, el INSERT espera a que termine. El
        # choque se deshace solo hasta aquí: la transacción de la operación sigue utilizable.
        with transaction.atomic():
            FormularioEnviado.objects.create(
                token=token, clase=formulario.clase, de=formulario.de, enviado_por=quien
            )
    except IntegrityError:
        enviado = FormularioEnviado.objects.filter(token=token).first()
        if enviado is None:  # otro choque: no es del token
            raise
        raise _respuesta(enviado, (formulario,)) from None


def anotar(token: uuid.UUID | None, registrado: int) -> None:
    """Anota lo que registró el envío de `token` (el pk del documento al que lleva su segundo
    envío), antes de cerrar la transacción en que se apartó. Sin token no anota nada."""
    if token is None:
        return
    if not FormularioEnviado.objects.filter(token=leido(token)).update(registrado=registrado):
        raise LookupError(f"El token {token} no está apartado: apártalo antes de anotar.")


def avisar(request, resto: str) -> None:
    """El mensaje del segundo envío, de nivel informativo: el inicio común y `resto`, que pone la
    pantalla («no se creó otro pedido. Para crear otro, abre el formulario de nuevo.»)."""
    messages.info(request, YA_SE_HABIA_ENVIADO + resto)


def _respuesta(enviado: FormularioEnviado, formularios) -> YaSeEnvio | Caduco:
    formulario = Formulario(enviado.clase, enviado.de)
    if formulario in formularios:
        return YaSeEnvio(formulario, enviado.registrado)
    return Caduco()
