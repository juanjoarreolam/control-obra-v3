from django import forms

from presupuesto.ficha_del_lote import SIN_ETAPA, SIN_MANZANA
from presupuesto.lotificacion import propuesta
from presupuesto.models import Etapa, Lote, Manzana
from presupuesto.opus.archivo import ArchivoInvalido, leer
from presupuesto.tipo_de_presupuesto import URBANIZACION, VIVIENDA, TipoDePresupuesto
from presupuesto.versiones import NivelDelArbol

# El archivo de vivienda de Arboleda pesa ~400 KB; esto deja margen de sobra.
TAMANO_MAXIMO = 20 * 1024 * 1024


class FormularioDeArchivo(forms.Form):
    archivo = forms.FileField(
        label="Archivo del importador",
        help_text="El .presupuesto.json.gz que genera «importar_opus» en tu equipo.",
    )

    def clean_archivo(self):
        archivo = self.cleaned_data["archivo"]
        if archivo.size > TAMANO_MAXIMO:
            raise forms.ValidationError("El archivo es demasiado grande para ser del importador.")
        contenido = archivo.read()
        try:
            leer(contenido)
        except ArchivoInvalido as error:
            raise forms.ValidationError(str(error)) from error
        self.contenido = contenido
        return archivo


SIN_LOTES = f"{URBANIZACION.label}: sin lotes, se requisita solo por partida de control"

# Al publicar la versión base (spec #525, punto 6): lo que implica cada tipo.
QUE_IMPLICA = {
    VIVIENDA: "Tiene lotes. Se requisita, se captura avance y se programa por lote. "
    "Su avance se lee como de vivienda.",
    URBANIZACION: "No tiene lotes. Se requisita y se captura por partida de control. "
    "Su avance se lee como de urbanización.",
}
SE_PUEDE_CAMBIAR = (
    "El tipo se puede cambiar solo mientras el presupuesto no tenga partidas de control."
)
ELIGE_EL_NIVEL = (
    f"Elige el nivel de lotificación: con «{VIVIENDA.label}», cada agrupador del nivel es un lote."
)


def _campo_de_nivel(
    niveles: list[NivelDelArbol], inicial: int | None, *, sin_lotes: bool
) -> forms.Field:
    """Cada nivel con sus agrupadores, ejemplos y hermanos idénticos; marca el propuesto. Con
    `sin_lotes`, primero la opción de quedarse sin lotes (urbanización)."""
    propuesto = propuesta(niveles)
    opciones = [("", SIN_LOTES)] if sin_lotes else []
    for nivel in niveles:
        partes = [
            f"Nivel {nivel.nivel}",
            f"{nivel.agrupadores} agrupador{'' if nivel.agrupadores == 1 else 'es'}",
            ", ".join(nivel.ejemplos) + ("…" if nivel.agrupadores > len(nivel.ejemplos) else ""),
        ]
        if nivel.identicos > 1:
            partes.append(f"{nivel.identicos} de {nivel.agrupadores} idénticos")
        if nivel.nivel == propuesto:
            partes.append("propuesto")
            if nivel.distintos:
                partes.append("difieren: " + ", ".join(nivel.distintos))
        opciones.append((nivel.nivel, " · ".join(partes)))
    return forms.TypedChoiceField(
        label="Nivel de lotificación",
        choices=opciones,
        coerce=int,
        empty_value=None,
        required=False,
        initial=inicial,
        widget=forms.RadioSelect,
        help_text="Cada agrupador del nivel elegido es un lote, con el nombre que trae de Opus. "
        "Se propone el nivel en el que los hermanos son idénticos.",
    )


class FormularioDeNivel(forms.Form):
    """Cambiar el nivel de lotificación de un presupuesto ya publicado."""

    def __init__(self, *args, niveles: list[NivelDelArbol], actual: int | None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["nivel_de_lotificacion"] = _campo_de_nivel(niveles, actual, sin_lotes=True)


class FormularioDePublicacion(forms.Form):
    """Nombre del presupuesto nuevo, tipo y nivel de lotificación (solo en la versión base) y
    cómo resolver cada clave que no coincide con la de otro presupuesto de la obra o con la de su
    almacén, con las opciones de cada conflicto (`ConflictoDeInsumo.opciones`). El destino se
    elige antes, al revisar.

    El tipo (el valor de `TipoDePresupuesto`: «vivienda», «urbanizacion») es el mismo dato que el
    nivel, en dos pasos (spec #525): «Vivienda» pide el nivel y
    «Urbanización» publica sin lotes aunque llegue uno (la pantalla lo oculta con CSS, sin JS).
    Llega marcado el tipo que propone `lotificacion.propuesta`."""

    def __init__(self, *args, revision, **kwargs):
        super().__init__(*args, **kwargs)
        if revision.presupuesto is None:
            self.fields["nombre"] = forms.CharField(
                label="Nombre del presupuesto nuevo",
                max_length=200,
                required=False,
                initial=revision.nombre,
                help_text="Por omisión, el nombre del proyecto en Opus.",
            )
        if revision.es_base:
            self.fields["tipo"] = forms.ChoiceField(
                label="¿De qué es este presupuesto?",
                choices=TipoDePresupuesto.choices,
                initial=URBANIZACION if revision.nivel_propuesto is None else VIVIENDA,
                widget=forms.RadioSelect,
                help_text=SE_PUEDE_CAMBIAR,
            )
            self.fields["nivel_de_lotificacion"] = _campo_de_nivel(
                revision.niveles, revision.nivel_propuesto, sin_lotes=False
            )
        for conflicto in revision.conflictos:
            self.fields[f"resolucion-{conflicto.clave}"] = forms.ChoiceField(
                label=f"{conflicto.clave}: {conflicto.que_se_decide}",
                choices=list(conflicto.opciones.items()),
                widget=forms.RadioSelect,
                required=False,
            )

    def clean(self):
        datos = super().clean()
        # Un nivel que no está entre las opciones ya trae su error: no se le suma el de elegirlo.
        falta = "nivel_de_lotificacion" not in self.errors and (
            datos.get("nivel_de_lotificacion") is None
        )
        if datos.get("tipo") == VIVIENDA and falta:
            self.add_error("nivel_de_lotificacion", ELIGE_EL_NIVEL)
        return datos

    def tipos(self) -> list[tuple]:
        """Cada opción de la pregunta del tipo con lo que implica, para pintarlas a mano."""
        return [(opcion, QUE_IMPLICA[opcion.data["value"]]) for opcion in self["tipo"]]

    def resoluciones(self) -> dict[str, str]:
        prefijo = "resolucion-"
        return {
            campo.removeprefix(prefijo): valor
            for campo, valor in self.cleaned_data.items()
            if campo.startswith(prefijo) and valor
        }

    def nivel_de_lotificacion(self) -> int | None:
        """El nivel elegido, o None sin lotes: siempre con «Urbanización», aunque llegue un nivel.
        En una versión siguiente no se pregunta (None: `publicar` conserva el del presupuesto)."""
        if self.cleaned_data.get("tipo") == URBANIZACION:
            return None
        return self.cleaned_data.get("nivel_de_lotificacion")


class FormularioDeLaFichaDelLote(forms.Form):
    """La manzana y la etapa de un lote, de los catálogos de su obra, y, si el lote es la vivienda
    (`con_orientacion`), su orientación; todas opcionales."""

    manzana = forms.ModelChoiceField(
        queryset=Manzana.objects.none(), required=False, empty_label=SIN_MANZANA
    )
    etapa = forms.ModelChoiceField(
        queryset=Etapa.objects.none(), required=False, empty_label=SIN_ETAPA
    )
    orientacion_del_lote = forms.CharField(
        label="Orientación",
        max_length=Lote._meta.get_field("orientacion").max_length,
        required=False,
        widget=forms.TextInput(attrs={"id": "orientacion_del_lote", "list": "orientaciones"}),
    )

    def __init__(self, *args, obra, con_orientacion=False, **kwargs):
        super().__init__(*args, **kwargs)
        if not con_orientacion:
            del self.fields["orientacion_del_lote"]
        self.fields["manzana"].queryset = Manzana.objects.filter(obra=obra).order_by("nombre")
        self.fields["etapa"].queryset = Etapa.objects.filter(obra=obra).order_by("nombre")
