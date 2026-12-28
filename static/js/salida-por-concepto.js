// La salida del almacén por partida y lote (almacen/salida_por_concepto.html): un campo por cada
// partida de las requisiciones con que llegó el insumo ([data-concepto] [data-campo] input) y un solo
// selector de unidad para todo el envío (almacen/_selector_de_unidad.html, con data-convertir-
// cantidades). Al cambiarlo, de la lista o con «Otra unidad…» (static/js/otra-unidad.js, que avisa
// con un «change»), con la pieza común static/js/convertir-cantidades.js (una sola petición al
// almacén; aquí no se multiplica ni se divide):
//
//   - lo escrito en cada campo se convierte de la unidad en que va (la del último cambio que llegó;
//     al abrir, la del selector) a la elegida. El máx de cada campo es la existencia en la de Opus,
//     sin redondear (data-exacta de [data-existencia]), que el almacén baja a las dos unidades
//     (tope_en_opus): lo que no pasaba de la existencia no pasa de ella en la nueva.
//   - la existencia ([data-existencia]) y el «Le toca» de cada renglón ([data-referencia]) toman el
//     texto de la elegida, que el servidor ya escribió para cada unidad del selector
//     (data-por-unidad); el encabezado dice su equivalente en la de Opus
//     ([data-existencia-en-opus]) y quita las equivalencias de las demás ([data-equivale]).
//     De una unidad recién dada de alta la página no trae textos: en la misma petición van la
//     existencia y cada «Le toca» desde la de Opus (data-exacta), sin tope, y se leen como los
//     escribe el almacén; también sin nada escrito.
//
// Mientras convierte, junto al selector se lee «Convirtiendo las cantidades…» y el formulario no se
// envía (la pieza); los textos siguen en la unidad anterior hasta que llega. Si la conversión
// falla, o una respuesta llega tarde, todo se queda en la última unidad convertida y nada se
// vacía. Lo escrito que el navegador no lee como cifra (el campo es numérico: «2e» llega vacío y
// marcado) no se pide: el selector regresa a la unidad de antes, todo o nada.
//
// Y «Agregar otra partida» ([data-otro-concepto]) deja la captura: con alguna cantidad escrita, antes
// pregunta en la emergente #ir-a-otra-partida, que ofrece volver o seguir sin registrar (una liga a
// donde iba). Sin nada escrito, o donde no hay emergentes, la liga funciona como siempre.
//
// Mejora progresiva: sin JavaScript, los textos van en la de Opus con las equivalencias a la vista,
// y lo escrito se registra en la unidad elegida tal cual. La validación que manda es la del
// servidor.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var formulario = document.querySelector("form[data-salida-por-concepto]");
  var liga = formulario && formulario.querySelector("a[data-otro-concepto]");
  var pregunta = document.getElementById("ir-a-otra-partida");
  if (!liga || !pregunta || typeof pregunta.showPopover !== "function") {
    return;
  }

  // Lo que el navegador no lee como cifra llega vacío y marcado: también está escrito.
  function hayAlgoEscrito() {
    var campos = formulario.querySelectorAll("[data-concepto] [data-campo] input");
    return Array.prototype.some.call(campos, function (campo) {
      return campo.value.trim() !== "" || (campo.validity && campo.validity.badInput);
    });
  }

  liga.addEventListener("click", function (evento) {
    // Con una tecla (otra pestaña), la captura se queda como está: no hay nada que preguntar.
    var enOtraPestana = evento.metaKey || evento.ctrlKey || evento.shiftKey || evento.altKey;
    if (evento.button === 0 && !enOtraPestana && hayAlgoEscrito()) {
      evento.preventDefault();
      pregunta.showPopover();
    }
  });

  // De regreso con «Atrás», la pregunta con que se fue ya está contestada.
  window.addEventListener("pageshow", function () {
    if (pregunta.matches(":popover-open")) {
      pregunta.hidePopover();
    }
  });
})();
(function () {
  "use strict";

  var formulario = document.querySelector("form[data-salida-por-concepto]");
  if (!formulario || !window.convertirCantidades) {
    return;
  }
  var componente = formulario.querySelector(
    "[data-selector-de-unidad][data-convertir-cantidades]"
  );
  var selector = componente ? componente.querySelector("select") : null;
  var existencia = document.querySelector("[data-existencia] [data-por-unidad]");
  if (!selector || !existencia) {
    return;
  }
  var enOpus = document.querySelector("[data-existencia-en-opus]");
  var campos = Array.prototype.slice.call(
    formulario.querySelectorAll("[data-concepto] [data-campo] input")
  );
  // La existencia y cada «Le toca», con su texto en cada unidad: {opción: «750 kilo»}.
  var cifras = [existencia].concat(
    Array.prototype.slice.call(formulario.querySelectorAll("[data-concepto] [data-referencia]"))
  );
  var textos = cifras.map(function (elemento) {
    return JSON.parse(elemento.dataset.porUnidad);
  });
  var maximo = existencia.dataset.exacta; // la existencia en la de Opus, sin redondear

  function conocida(opcion) {
    return Object.prototype.hasOwnProperty.call(textos[0], opcion);
  }

  function mostrar(opcion) {
    cifras.forEach(function (elemento, i) {
      if (Object.prototype.hasOwnProperty.call(textos[i], opcion)) {
        elemento.textContent = textos[i][opcion];
      }
    });
    if (enOpus) {
      enOpus.hidden = opcion === "";
    }
  }

  // Se quitan, no se ocultan: oculta al final del encabezado, dejaría colgando su separador.
  document.querySelectorAll("[data-equivale]").forEach(function (equivale) {
    equivale.remove();
  });
  mostrar(selector.value);

  window.convertirCantidades(formulario, selector, function (a, de) {
    var noEsCifra = campos.some(function (campo) {
      return campo.validity && campo.validity.badInput;
    });
    if (noEsCifra) {
      return { noSePide: true };
    }
    var escritos = campos.filter(function (campo) {
      return de !== a && campo.value.trim() !== "";
    });
    var entradas = escritos.map(function (campo) {
      return { campo: campo, de: de, a: a, cantidad: campo.value.trim(), tope_en_opus: maximo };
    });
    if (!conocida(a)) {
      cifras.forEach(function (elemento, i) {
        entradas.push({
          de: "",
          a: a,
          cantidad: elemento.dataset.exacta,
          aplicar: function (convertida) {
            textos[i][a] = convertida.cifra + " " + convertida.nombre;
          },
        });
      });
    }
    return {
      entradas: entradas,
      aplicar: function () {
        mostrar(a);
      },
    };
  });
})();
