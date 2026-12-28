"""Lo que mostraba una pantalla al abrirla, para que guardarla no regrese lo que otra persona cambió
mientras tanto: **lo que la persona no tocó nunca se reescribe** (spec #186).

    lo_que_queda(mostrado, enviado, ahora, *, juntos=False) -> dict   # la regla, campo por campo
    Cambiaron                          # otro cambió lo mismo que ella: no se guarda nada
    ConLoMostrado                      # el formulario que manda lo que mostraba cada campo
        lo_mostrado() -> dict          # ya válido: lo que mostraba cada campo
        rechazar(cambiaron, porque="") # dice lo que dice ahora y vuelve a pintarse con eso

    juzgar(mostrado, enviado, ahora, *, por_un_atajo=False) -> Juicio  # la regla, renglón entero
    NO_SE_SABE                         # lo mostrado de un renglón que no llegó o no se lee
    los_que_otro_cambio(juicios) -> list  # los renglones que por eso no se guardaron
    aviso_de_cambios(n, que) -> str    # cuántos renglones o partidas no se guardaron

El formulario manda, junto a cada campo, lo que mostraba al abrir (el `show_hidden_initial` de
Django: `initial-<campo>`), también el que se abrió vacío. La vista le pasa `lo_mostrado()` a la
operación, y la operación, **con la fila ya tomada**, pregunta `lo_que_queda`: antes de tomarla, dos
envíos a la vez se colarían. De cada campo:

- si llega igual a lo que mostraba, la persona no lo tocó: queda lo de ahora;
- si lo cambió y nadie más, queda lo suyo; también si otro ya puso lo mismo;
- si otro lo cambió a otra cosa, `Cambiaron`: no se guarda nada, ni lo demás del envío.

Una lista (los permisos de un rol) son casillas sueltas: queda la de ahora con las que ella marcó y
sin las que desmarcó, así que nunca choca. Tampoco una casilla sola: si los dos la cambiaron, la
dejaron igual. `juntos` es para los datos que solo valen juntos (la imagen de una firma, su nombre y
su cargo): si ella tocó alguno, choca cualquiera que otro haya cambiado.

En una captura de muchos renglones, el que otro cambió se rechaza solo y los demás se guardan: ahí
la operación pregunta `juzgar` por cada renglón, también con lo leído bajo el candado, y decide qué
hace con el `Juicio`. El renglón se compara entero (cantidad y unidad, las semanas de una partida).
Cómo viaja lo mostrado, y el texto del renglón, son de cada pantalla.

Lo que no trae lo que mostraba (una operación que se llama sin pantalla, o una página abierta antes
de instalar esto) se guarda como llega. No conoce modelos: compara valores."""

import datetime
from collections.abc import Collection, Mapping
from decimal import Decimal
from enum import Enum, auto

from django import forms
from django.core.exceptions import ValidationError
from django.utils.html import format_html_join

from cuentas.fechas import fecha


class Cambiaron(Exception):
    """Otra persona cambió algo que la de esta pantalla también cambió. `chocan`: esos campos;
    `ahora`: lo que dice hoy cada campo; `queda`: lo mismo con lo que ella escribió encima."""

    def __init__(self, chocan: list[str], queda: dict, ahora: dict):
        super().__init__(f"Cambiaron mientras tanto: {', '.join(chocan)}.")
        self.chocan, self.queda, self.ahora = chocan, queda, ahora


def lo_que_queda(
    mostrado: Mapping | None, enviado: Mapping, ahora: Mapping, *, juntos: bool = False
) -> dict:
    """Lo que debe quedar en cada campo de `enviado`, contra lo que la pantalla mostraba y lo que
    dice `ahora` la fila, ya tomada. `Cambiaron` si otro cambió lo mismo."""
    mostrado = {**ahora, **(mostrado or {})}
    ahora = {campo: ahora[campo] for campo in enviado}
    queda = {campo: _queda(mostrado[campo], enviado[campo], ahora[campo]) for campo in enviado}
    tocados = [campo for campo in enviado if not _iguales(enviado[campo], mostrado[campo])]
    chocan = [
        campo
        for campo in (enviado if juntos and tocados else tocados)
        if not _es_lista(enviado[campo])
        and not _iguales(ahora[campo], mostrado[campo])
        and not _iguales(ahora[campo], enviado[campo])
    ]
    if chocan:
        raise Cambiaron(chocan, queda, ahora)
    return queda


def _queda(mostrado, enviado, ahora):
    if _es_lista(enviado):
        mostrado, enviado = set(mostrado), set(enviado)
        return sorted((set(ahora) | (enviado - mostrado)) - (mostrado - enviado))
    return ahora if _iguales(enviado, mostrado) else enviado


def _es_lista(valor) -> bool:
    return isinstance(valor, Collection) and not isinstance(valor, str)


def _iguales(uno, otro) -> bool:
    return _comparable(uno) == _comparable(otro)


def _comparable(valor):
    """Un texto, como lo devuelve el navegador: con sus saltos de línea y sin los espacios de los
    extremos, que el campo quita. Una lista, sin orden."""
    if isinstance(valor, str):
        return valor.replace("\r\n", "\n").strip()
    return set(valor) if _es_lista(valor) else valor


NO_SE_SABE = object()  # lo mostrado no llegó o no se lee


class Juicio(Enum):
    """Qué pasa con un renglón que llega de una captura de muchos."""

    SIN_TOCAR = auto()  # llega igual a lo mostrado: no se escribe
    YA_LO_DICE = auto()  # llega igual a lo de ahora: no se escribe ni se avisa
    OTRO_LO_CAMBIO = auto()  # lo tocó, y lo de ahora ya no es lo mostrado
    SE_GUARDA = auto()


def juzgar(mostrado, enviado, ahora, *, por_un_atajo: bool = False) -> Juicio:
    """El juicio de un renglón entero, comparado con `==`: lo que mostraba la pantalla (o
    `NO_SE_SABE`: se guarda como llega), lo que llega y lo que dice ahora, ya tomado.
    `por_un_atajo`: lo puso un atajo de la pantalla, así que no hay «sin tocar» aunque coincida con
    lo mostrado."""
    if not por_un_atajo and enviado == mostrado:
        return Juicio.SIN_TOCAR
    if enviado == ahora:
        return Juicio.YA_LO_DICE
    if mostrado is not NO_SE_SABE and ahora != mostrado:
        return Juicio.OTRO_LO_CAMBIO
    return Juicio.SE_GUARDA


def los_que_otro_cambio[Clave](juicios: Mapping[Clave, Juicio]) -> list[Clave]:
    """De los `juicios` de una captura, por la clave de cada renglón: los que no se guardaron porque
    otra persona los cambió, en su orden."""
    return [clave for clave, juicio in juicios.items() if juicio is Juicio.OTRO_LO_CAMBIO]


# De cada cosa que se cuenta en el aviso: su plural y cómo se le dice después.
_EN_EL_AVISO = {"renglón": ("renglones", "lo"), "partida": ("partidas", "la")}


def aviso_de_cambios(n: int, que: str) -> str:
    """El aviso de arriba de los `n` que no se guardaron porque otra persona los cambió. `que`:
    «renglón» o «partida»."""
    plural, cual = _EN_EL_AVISO[que]
    if n == 1:
        return f"1 {que} cambió mientras capturabas: no se guardó. Vuelve a revisar{cual}."
    return f"{n} {plural} cambiaron mientras capturabas: no se guardaron. Vuelve a revisar{cual}s."


class _ListaOculta(forms.HiddenInput):
    """Una lista de claves en un solo campo oculto, separadas por comas: así viaja también la que se
    abrió vacía, que en un campo por clave no se distingue de la que no se mandó."""

    def format_value(self, value):
        return ",".join(map(str, value or ()))

    def value_from_datadict(self, data, files, name):
        valor = data.get(name)
        return None if valor is None else [clave for clave in valor.split(",") if clave]


class ConLoMostrado:
    """El formulario que corrige algo: manda lo que mostraba cada campo al abrirlo. Va antes de la
    clase del formulario. Un alta (sin `initial`) no lo manda: no hay nada que regresar. Un campo
    que ya es oculto lleva en sí mismo lo que mostraba. `{{ form }}` y `{{ form.campo }}` lo pintan
    solos; la plantilla que pinta un campo por partes, u oculto, pinta aparte `lo_que_mostraba` u
    `oculto`."""

    # Cómo se lee un valor en el aviso, si no basta con escribirlo: {campo: función} (los montos).
    SE_LEE = {}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._poner_los_ocultos()

    def _poner_los_ocultos(self) -> None:
        """Marca cada campo que manda lo que mostraba. El formulario que agrega sus campos después
        de `super().__init__` la llama otra vez cuando ya están todos."""
        for nombre, campo in self.fields.items():
            if isinstance(campo, forms.MultipleChoiceField):
                campo.hidden_widget = _ListaOculta
            campo.show_hidden_initial = (
                bool(self.initial) and not campo.widget.is_hidden and self._se_sabe(nombre)
            )

    @property
    def lo_que_mostraba(self):
        """Los campos ocultos con lo que mostraba cada uno."""
        return format_html_join("\n", "{}", ((self.oculto(nombre),) for nombre in self.fields))

    def oculto(self, nombre: str):
        """El campo oculto con lo que mostraba `nombre`; nada si no se manda."""
        if not self.fields[nombre].show_hidden_initial:
            return ""
        return self[nombre].as_hidden(only_initial=True)

    def lo_mostrado(self) -> dict:
        """Tras validar: lo que mostraba cada campo, leído como lo lee el campo. No está el que la
        página no mandó, ni el que no se lee. El deshabilitado muestra lo de ahora: no se toca."""
        mostrado = {}
        for nombre, campo in self.fields.items():
            if campo.disabled:
                mostrado[nombre] = self.cleaned_data.get(nombre)
            elif self._se_sabe(nombre):
                try:
                    valor = campo.to_python(self._valor_mostrado(nombre))
                except ValidationError:
                    continue
                if not isinstance(valor, Decimal) or valor.is_finite():
                    mostrado[nombre] = valor
        return mostrado

    def rechazar(self, cambiaron: Cambiaron, porque: str = "") -> None:
        """No se guardó: lo dice junto a cada campo que chocó, con lo que dice ahora, o arriba con
        `porque` si lo trae. El formulario vuelve con lo que la persona escribió y, en lo que no
        tocó, con lo de ahora; y todo cuenta como mostrado: si lo reenvía, gana lo suyo."""
        self.data = self.data.copy()
        for nombre in cambiaron.ahora.keys() & self.fields.keys():
            campo = self.fields[nombre]
            if not campo.widget.is_hidden:
                campo.show_hidden_initial = True
                self._poner(self.add_prefix(nombre), campo.prepare_value(cambiaron.queda[nombre]))
            de_ahora = campo.prepare_value(cambiaron.ahora[nombre])
            if _es_lista(de_ahora):
                de_ahora = _ListaOculta().format_value(de_ahora)
            self._poner(self._donde_lo_dice(nombre), de_ahora)
        if porque:
            self.add_error(None, porque)
            return
        for nombre in cambiaron.chocan:
            ahora = self._como_se_lee(nombre, cambiaron.ahora[nombre])
            self.add_error(nombre, f"Cambió mientras capturabas: {ahora}. Vuelve a revisarlo.")

    def _donde_lo_dice(self, nombre: str) -> str:
        """El nombre del campo que trae lo que mostraba `nombre`."""
        if self.fields[nombre].widget.is_hidden:
            return self.add_prefix(nombre)
        return self.add_initial_prefix(nombre)

    def _se_sabe(self, nombre: str) -> bool:
        """¿La página dijo lo que mostraba `nombre`? Sin enviar, siempre lo va a decir."""
        return not self.is_bound or self._donde_lo_dice(nombre) in self.data

    def _valor_mostrado(self, nombre: str):
        widget = self.fields[nombre].hidden_widget()
        return self._widget_data_value(widget, self._donde_lo_dice(nombre))

    def _poner(self, nombre: str, valor) -> None:
        if _es_lista(valor):
            self.data.setlist(nombre, [str(uno) for uno in valor])
        else:
            self.data[nombre] = "" if valor is None else str(valor)

    def _como_se_lee(self, nombre: str, valor) -> str:
        if valor in (None, ""):
            return "ahora está vacío"
        campo = self.fields[nombre]
        if nombre in self.SE_LEE:
            return f"ahora dice {self.SE_LEE[nombre](valor)}"
        if isinstance(valor, datetime.date):
            return f"ahora dice {fecha(valor)}"
        if isinstance(campo, forms.ChoiceField) and isinstance(valor, str):
            valor = dict(campo.choices).get(valor, valor)
        return f"ahora dice «{valor}»"
