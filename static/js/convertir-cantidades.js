// La conversión de un selector de unidad con muchos campos («Editar cantidades» de la requisición,
// static/js/unidad-al-editar.js; el paso de las cantidades de «Agregar por insumo»,
// static/js/agregar-por-insumo-unidad.js, y la salida del almacén por partida y lote,
// static/js/salida-por-concepto.js): al cambiar el selector, una sola petición al almacén con
// todo lo escrito. Cada pantalla le dice sus campos y aplica lo convertido; esto lleva el protocolo:
//
//   convertirCantidades(formulario, selector, preparar)
//
// - `formulario`: el de la captura, de donde sale la ficha CSRF (X-CSRFToken), y el que no se envía
//   mientras convierte (en «Agregar por insumo» el selector va en otro, el de «Ver»).
// - `selector`: el <select> del componente de unidad (almacen/_selector_de_unidad.html), que trae
//   la ruta (data-convertir-cantidades, `almacen:convertir_cantidades`) y los decimales del campo
//   (data-decimales).
// - `preparar(a, anterior)`: al cambiar el selector, con la opción elegida y la de antes (en la
//   que va lo escrito, la del último cambio que llegó). Devuelve {entradas, aplicar, fallo}:
//     entradas: lo que se le pide al almacén, cada una {de, a, cantidad, tope_de, tope_a} o, en
//       lugar de los dos topes, tope_en_opus (el máx en la de Opus). `de` y `a` son opciones del
//       selector; sin `cantidad`, la entrada solo pide el nombre de `a` (entonces sin `de`).
//       Además, si es un campo, `campo` (el <input> de lo escrito): al llegar toma la convertida,
//       salvo que mientras tanto se haya tecleado otra cosa en él (lo tecleado ya va en la nueva);
//       si es una cifra que no es un campo, `aplicar(convertida)`, lo que hace la pantalla con ella.
//       Con `que_llegue`, lo escrito, si no es cero, tiene que llegar en `a` a lo menos que se
//       escribe en el campo (0.0001 con 4 decimales); si no, la conversión falla.
//     aplicar(convertidas): al llegar, en el orden de las entradas: lo que respondió el almacén
//       ({nombre, exacta, cifra}: la convertida como se escribe en el campo y como se lee) y, de las
//       que llevan campo, `tecleada` (se tecleó otra cosa: no se tocó).
//     fallo(error): opcional, si la conversión falla, ya con el selector de regreso: el cuerpo del
//       error del almacén ({error, no_llega} si no llegó lo escrito) o null si no dijo nada.
//   Sin entradas no se pide nada y `aplicar([])` va al instante. Si en lugar de eso devuelve
//   {noSePide: true} (lo escrito no se puede pedir: el navegador no lo lee como cifra), no se pide
//   nada y es como una conversión que falla: el selector regresa, nada cambia y va `fallo(null)`.
//
// Solo cuenta el último cambio: una respuesta vieja no pisa a la nueva. Si la conversión falla
// (la ruta rechaza alguna entrada, o no responde bien), el selector regresa a la opción de antes y
// nada cambia. Aquí no se multiplica ni se divide: convierte el almacén.
//
// La espera: desde el cambio hasta que llega o falla la conversión del último cambio, junto al
// selector se lee «Convirtiendo las cantidades…» (un role="status" que pone este script, con
// data-convirtiendo) y `formulario` no se envía, ni con su botón ni con Enter: lo escrito aún va en
// la unidad anterior. Al llegar se envía al primer clic; no se envía solo. Si el último cambio no
// pide nada, no hay espera. La espera es de este selector y su formulario: el que trae otra
// pantalla sin recargar (otro lote en «Editar cantidades») llama de nuevo y no hereda la anterior.
// Esto escucha el envío en captura, en el formulario: un script que también lo atiende (los que
// apagan campos al enviar) lo ve después, detenido, y mira `defaultPrevented`.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var CLAVES = ["de", "a", "cantidad", "tope_de", "tope_a", "tope_en_opus", "que_llegue"];

  function cuerpoDe(entrada) {
    var cuerpo = {};
    CLAVES.forEach(function (clave) {
      if (entrada[clave] !== undefined && entrada[clave] !== null) {
        cuerpo[clave] = String(entrada[clave]);
      }
    });
    return cuerpo;
  }

  function pedir(componente, formulario, entradas) {
    var ficha = formulario.querySelector("input[name=csrfmiddlewaretoken]");
    return fetch(new URL(componente.dataset.convertirCantidades, window.location.href), {
      method: "POST",
      credentials: "same-origin",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        "X-CSRFToken": ficha ? ficha.value : "",
      },
      body: JSON.stringify({
        decimales: componente.dataset.decimales,
        entradas: entradas.map(cuerpoDe),
      }),
    }).then(function (respuesta) {
      if (!respuesta.ok) {
        // El error del almacén, si lo dice, para `fallo`.
        return respuesta.json().then(
          function (cuerpo) {
            throw Object.assign(new Error(String(respuesta.status)), { cuerpo: cuerpo });
          },
          function () {
            throw new Error(String(respuesta.status));
          }
        );
      }
      return respuesta.json();
    });
  }

  window.convertirCantidades = function (formulario, selector, preparar) {
    var componente = selector.closest("[data-selector-de-unidad][data-convertir-cantidades]");
    if (!componente) {
      return;
    }
    var anterior = selector.value; // la opción en que va lo escrito
    var pedida = 0; // el último cambio: una respuesta vieja no pisa a la nueva
    var esperando = false;

    var aviso = document.createElement("span");
    aviso.className = "tenue";
    aviso.setAttribute("role", "status");
    aviso.dataset.convirtiendo = "";
    aviso.hidden = true;
    componente.appendChild(aviso);

    function esperar(si) {
      esperando = si;
      aviso.textContent = si ? "Convirtiendo las cantidades…" : "";
      aviso.hidden = !si;
    }

    // En captura: antes que los demás que atienden el envío (editar-cantidades.js, en el documento).
    formulario.addEventListener(
      "submit",
      function (evento) {
        if (esperando) {
          evento.preventDefault();
        }
      },
      true
    );

    function llegaron(lo, escritos, respuesta) {
      var convertidas = lo.entradas.map(function (entrada, i) {
        var convertida = Object.assign({}, (respuesta.entradas || [])[i]);
        if (entrada.campo) {
          convertida.tecleada = entrada.campo.value.trim() !== escritos[i];
          if (!convertida.tecleada && convertida.exacta !== undefined) {
            entrada.campo.value = convertida.exacta;
          }
        }
        if (entrada.aplicar) {
          entrada.aplicar(convertida);
        }
        return convertida;
      });
      if (lo.aplicar) {
        lo.aplicar(convertidas);
      }
    }

    selector.addEventListener("change", function () {
      var a = selector.value;
      var esta = (pedida += 1);
      var lo = preparar(a, anterior) || {};
      if (lo.noSePide) {
        esperar(false);
        selector.value = anterior;
        if (lo.fallo) {
          lo.fallo(null);
        }
        return;
      }
      lo.entradas = lo.entradas || [];
      if (!lo.entradas.length) {
        anterior = a;
        esperar(false);
        llegaron(lo, [], { entradas: [] });
        return;
      }
      esperar(true);
      var escritos = lo.entradas.map(function (entrada) {
        return entrada.campo ? entrada.campo.value.trim() : null;
      });
      pedir(componente, formulario, lo.entradas)
        .then(function (respuesta) {
          if (esta !== pedida) {
            return;
          }
          anterior = a;
          esperar(false);
          llegaron(lo, escritos, respuesta);
        })
        .catch(function (error) {
          if (esta !== pedida) {
            return;
          }
          // Lo escrito sigue en la de antes: el selector regresa a ella.
          esperar(false);
          selector.value = anterior;
          if (lo.fallo) {
            lo.fallo((error && error.cuerpo) || null);
          }
        });
    });
  };
})();
