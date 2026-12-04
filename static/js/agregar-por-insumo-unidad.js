// «Agregar por insumo», paso 3 (compras/agregar_por_insumo_cantidades.html): la unidad de cada
// insumo. El selector del encabezado del insumo (almacen/_selector_de_unidad.html, en su
// formulario de «Ver») es uno para todas sus celdas. Al cambiarlo, con la pieza común
// static/js/convertir-cantidades.js (una sola petición al almacén por cambio; aquí no se
// multiplica ni se divide):
//
//   - lo escrito en cada celda del insumo ([data-celda] input) y en su «a cada lote»
//     ([data-a-cada-lote]) se convierte de la unidad en que va (la del envío, en el campo
//     escondido [data-unidad-de-las-celdas]) a la elegida. Lo que no pasaba de la sugerencia no pasa
//     de ella en la nueva (tope_de y tope_a: la sugerencia de la celda en cada unidad, como se
//     escribe en el campo, en su data-sugerencia); «a cada lote» va sin topes y no escribe en sus
//     celdas, que ya se convirtieron cada una. Cada celda que cambia avisa con un «input».
//   - lo escrito en una celda que no llega a lo menos que se escribe en la nueva (0.0001: quedaría
//     en «0», que no se agrega) detiene el cambio: el selector regresa, nada cambia y junto a él se
//     lee el porqué ([data-no-llega], «0.0003 bulto no llega a 0.0001 caja: …»);
//   - al llegar, y no antes: cada texto del insumo que va en su unidad ([data-por-unidad], en su
//     sección y en su renglón de la lista: lo que falta, lo que ya lleva, el saldo de la obra y el
//     aviso de rebasarlo, el nombre de la unidad y, en el placeholder de cada celda, su
//     sugerencia) toma el de la elegida, que el servidor ya
//     escribió para cada una; el campo escondido dice la elegida (en ella llega lo escrito), y se
//     avisa al formulario («unidad-elegida», con el campo y la opción): static/js/
//     agregar-por-insumo-ayudas.js la pone en la dirección, para que recargar, «Atrás» y «Otra
//     unidad…» vuelvan en ella.
//
// Mientras convierte, junto al selector se lee «Convirtiendo las cantidades…» y el formulario de
// las celdas no se envía, de ninguna manera: lo escrito aún va en la unidad anterior (la pieza).
// «Ver», que sin JavaScript vuelve a abrir el paso en la unidad elegida, se esconde. Si la
// conversión falla, el selector regresa a la unidad de antes y nada cambia; una respuesta vieja no
// pisa a la nueva, y lo que se tecleó mientras tanto ya va en la nueva.
//
// Mejora progresiva: la validación que manda es la del servidor.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var formulario = document.querySelector("form[data-captura-por-insumo]");
  if (!formulario || !window.convertirCantidades) {
    return;
  }
  formulario.querySelectorAll("[data-de-insumo]").forEach(preparar);

  function preparar(seccion) {
    var componente = seccion.querySelector("[data-selector-de-unidad][data-convertir-cantidades]");
    var selector = componente ? componente.querySelector("select") : null;
    var escondido = seccion.querySelector("[data-unidad-de-las-celdas]");
    if (!selector || !escondido) {
      return;
    }
    var ver = seccion.querySelector("[data-ver-en-la-unidad]");
    if (ver) {
      ver.hidden = true;
    }
    var noLlega = seccion.querySelector("[data-no-llega]");
    var renglon = formulario.querySelector(
      '[data-insumos] [data-insumo="' + seccion.dataset.deInsumo + '"]'
    );

    function enSuUnidad() {
      var todos = Array.prototype.slice.call(seccion.querySelectorAll("[data-por-unidad]"));
      if (!renglon) {
        return todos;
      }
      return todos.concat(Array.prototype.slice.call(renglon.querySelectorAll("[data-por-unidad]")));
    }

    function mostrar(opcion) {
      enSuUnidad().forEach(function (elemento) {
        var textos = JSON.parse(elemento.dataset.porUnidad);
        if (!Object.prototype.hasOwnProperty.call(textos, opcion)) {
          return;
        }
        if (elemento.tagName === "INPUT") {
          elemento.placeholder = textos[opcion];
        } else {
          elemento.textContent = textos[opcion];
        }
      });
    }

    function avisar(texto) {
      if (noLlega) {
        noLlega.textContent = texto;
        noLlega.hidden = !texto;
      }
    }

    function sugerencia(campo, opcion) {
      var en = JSON.parse(campo.dataset.sugerencia || "{}");
      return Object.prototype.hasOwnProperty.call(en, opcion) ? en[opcion] : null;
    }

    // Lo que se le pide al almacén por `campo`, escrito en la opción `de`, al pasar a `a`.
    function entrada(campo, de, a) {
      var aCadaLote = campo.hasAttribute("data-a-cada-lote");
      return {
        campo: campo,
        de: de,
        a: a,
        cantidad: campo.value.trim(),
        tope_de: aCadaLote ? null : sugerencia(campo, de),
        tope_a: aCadaLote ? null : sugerencia(campo, a),
        que_llegue: aCadaLote ? null : "1",
      };
    }

    // La pieza arranca en la opción en que va lo escrito: la del envío.
    selector.value = escondido.value;
    window.convertirCantidades(formulario, selector, function (a) {
      var de = escondido.value;
      avisar("");
      var escritos = Array.prototype.filter.call(
        seccion.querySelectorAll("[data-celda] input, input[data-a-cada-lote]"),
        function (campo) {
          return de !== a && campo.value.trim() !== "";
        }
      );
      return {
        entradas: escritos.map(function (campo) {
          return entrada(campo, de, a);
        }),
        aplicar: function (convertidas) {
          // Antes de avisar: lo que suma y lo que rebasa se leen en la unidad del envío.
          escondido.value = a;
          mostrar(a);
          escritos.forEach(function (campo, i) {
            // «a cada lote» no avisa: escribiría en sus celdas lo suyo, sin el tope de cada una.
            if (!convertidas[i].tecleada && !campo.hasAttribute("data-a-cada-lote")) {
              campo.dispatchEvent(new Event("input", { bubbles: true }));
            }
          });
          seccion.dispatchEvent(
            new CustomEvent("unidad-elegida", {
              bubbles: true,
              detail: { campo: escondido.name, opcion: a },
            })
          );
        },
        fallo: function (error) {
          if (error && error.no_llega) {
            avisar(error.error);
          }
        },
      };
    });
  }
})();
