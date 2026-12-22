// «Editar cantidades» de la requisición sin enviar (compras/requisicion.html): el selector de
// unidad del encabezado del insumo (almacen/_selector_de_unidad.html, `FormularioDeEdicion.unidad`)
// es uno para todos sus renglones. Al cambiarlo, lo escrito en cada campo de cantidad del
// formulario (form[data-edicion] input[data-unidad]) se convierte de la unidad en que va a la
// elegida, y su rótulo ([data-unidad-del-campo]) la nombra. Convierte el almacén, todo en una sola
// petición, con la pieza común static/js/convertir-cantidades.js (data-convertir-cantidades del
// selector, a sus data-decimales): aquí no se multiplica ni se divide. Aquí se decide en qué unidad
// va cada campo (data-en: la opción de su unidad) y qué se le pide al almacén de cada uno: su
// cantidad, con lo que su renglón puede tomar sin rebasar el saldo por requisitar
// (data-cabe-en-opus: lo que cabía sigue cabiendo al convertirse), o, si está vacío, solo el nombre
// de la unidad para su rótulo. «La de cada renglón» regresa cada campo a la unidad de su renglón
// (data-unidad del campo: su opción en el selector; el nombre guardado, en data-suya del rótulo), y
// el que ya va en la elegida no se pide.
//
// Un renglón en una unidad que ya no aplica (data-ya-no-aplica del campo, ADR 0019) no se
// convierte: su factor va contra la unidad de Opus anterior. Al dejarla, o al volver a ella, su
// campo se vacía para escribirlo en la elegida, y queda requerido: vacío no quita el renglón,
// static/js/editar-cantidades.js no deja guardar hasta que se escriba (0 sí lo quita).
//
// Un renglón que va en su unidad con otro nombre o factor que los de hoy (data-no-es-la-de-hoy,
// con el nombre de hoy) pasa a la de hoy si se elige su unidad (otra que la de arranque,
// unidad_al_abrir; la misma regla que static/js/editar-cantidades.js): su cifra no cambia y su
// rótulo nombra la de hoy, no la suya.
//
// La pieza común lleva lo demás: si la conversión falla, el selector regresa a la unidad de antes y
// ningún campo cambia; una respuesta vieja no pisa a la nueva, y lo que se tecleó mientras tanto ya
// va en la nueva. Cada campo que cambia (de cifra o de unidad) avisa con un «input». La unidad dada
// de alta en la ventana «Otra unidad…» (static/js/otra-unidad.js) llega como un «change» del
// selector, con su opción nueva: se convierte igual.
//
// Mejora progresiva: sin JavaScript, lo escrito se guarda tal cual en la unidad elegida.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var LA_DE_CADA_RENGLON = "cada"; // la opción de compras.forms.FormularioDeEdicion

  iniciar();
  // static/js/editar-cantidades.js cambia el formulario sin recargar: atiende el nuevo.
  document.addEventListener("por-insumo:edicion", iniciar);

  function iniciar() {
    var formulario = document.querySelector("form[data-edicion]");
    var componente = formulario
      ? formulario.querySelector("[data-selector-de-unidad][data-convertir-cantidades]")
      : null;
    var selector = componente ? componente.querySelector("select") : null;
    if (!selector || !window.convertirCantidades) {
      return;
    }
    var campos = Array.prototype.slice.call(formulario.querySelectorAll("input[data-unidad]"));

    // La opción de la unidad en que va `campo` con el selector en `opcion`.
    function unidadDe(campo, opcion) {
      return opcion === LA_DE_CADA_RENGLON ? campo.dataset.unidad : opcion;
    }

    // ¿Pasar a la opción `a` lleva a `campo` a la de hoy de su unidad? Si es la suya, elegida, y
    // va en ella con otro nombre o factor (data-no-es-la-de-hoy).
    function aLaDeHoy(campo, a) {
      var alAbrir = formulario.querySelector('[name="unidad_al_abrir"]');
      return (
        campo.dataset.noEsLaDeHoy !== undefined &&
        a === campo.dataset.unidad &&
        !(alAbrir && alAbrir.value === a)
      );
    }

    campos.forEach(function (campo) {
      // El que ya trae en qué unidad va (lo que conservó editar-cantidades.js al cambiar de
      // lote) se queda así.
      if (campo.dataset.en === undefined) campo.dataset.en = unidadDe(campo, selector.value);
    });

    // Qué le toca a `campo` al pasar a la opción `a`: si se vacía, si su unidad es la de su renglón
    // (`suya`: su rótulo dice el nombre guardado) y, si hace falta, la entrada con que el almacén
    // le da su cantidad y el nombre de la unidad.
    function paso(campo, a) {
      var de = campo.dataset.en;
      var destino = unidadDe(campo, a);
      var escrito = campo.value.trim();
      var deHoy = aLaDeHoy(campo, a);
      var uno = {
        campo: campo,
        antes: campo.value,
        de: de,
        destino: destino,
        suya: destino === campo.dataset.unidad && !deHoy,
        deHoy: deHoy,
        vaciar: false,
        entrada: null,
      };
      if (de === destino) {
        return uno;
      }
      var noSeConvierte =
        campo.dataset.yaNoAplica !== undefined &&
        (de === campo.dataset.unidad || destino === campo.dataset.unidad);
      uno.vaciar = noSeConvierte && escrito !== "";
      var conCantidad = escrito !== "" && !noSeConvierte;
      if (!conCantidad && uno.suya) {
        return uno;
      }
      // Sin cantidad, solo el nombre: la que ya no aplica no es de las del almacén.
      uno.entrada = conCantidad
        ? {
            campo: campo,
            de: de,
            a: destino,
            cantidad: escrito,
            tope_en_opus: campo.dataset.cabeEnOpus,
          }
        : { campo: campo, a: destino };
      return uno;
    }

    function aplicar(uno, convertida) {
      var campo = uno.campo;
      if (uno.vaciar && !(convertida && convertida.tecleada)) {
        campo.value = "";
        campo.required = true; // vacío no quita el renglón: editar-cantidades.js pide su cantidad
      }
      var rotulo = campo.parentNode.querySelector("[data-unidad-del-campo]");
      if (rotulo && uno.suya) {
        rotulo.textContent = rotulo.dataset.suya;
      } else if (rotulo && convertida) {
        rotulo.textContent = convertida.nombre;
      } else if (rotulo && uno.deHoy) {
        rotulo.textContent = campo.dataset.noEsLaDeHoy; // el nombre de hoy, sin pedirlo al almacén
      }
      campo.dataset.en = uno.destino;
      if (campo.value !== uno.antes || uno.destino !== uno.de) {
        campo.dispatchEvent(new Event("input", { bubbles: true }));
      }
    }

    window.convertirCantidades(formulario, selector, function (a) {
      var pasos = campos.map(function (campo) {
        return paso(campo, a);
      });
      var entradas = [];
      pasos.forEach(function (uno) {
        if (uno.entrada) {
          uno.cual = entradas.length;
          entradas.push(uno.entrada);
        }
      });
      return {
        entradas: entradas,
        aplicar: function (convertidas) {
          pasos.forEach(function (uno) {
            aplicar(uno, uno.entrada ? convertidas[uno.cual] : null);
          });
        },
      };
    });
  }
})();
