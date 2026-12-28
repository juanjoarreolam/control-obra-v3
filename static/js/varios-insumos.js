// Varios insumos en la misma captura de la requisición (compras/agregar_insumo.html y
// compras/agregar_cantidad.html).
//
// Paso 3, un formulario con data-marcar: el botón [data-continuar] dice cuántos insumos van
// marcados («Continuar con 3 insumos»).
//
// Paso 4, un formulario con data-pasador y varios bloques [data-bloque] (uno por insumo, cada
// uno con su data-captura para static/js/capturas.js): los muestra uno a la vez, con
//
//   [data-pasador-nav]        la cuenta («Insumo 2 de 5») [data-pasador-cuenta] y los puntos de
//                             avance [data-pasador-puntos], uno por insumo y uno de la revisión
//   [data-pasador-acciones]   en cada bloque: [data-anterior], [data-siguiente] y [data-quitar]
//   [data-revision]           la revisión final: cada insumo con su cantidad y unidad, marcando
//                             los que rebasan sin motivo; tocar uno vuelve a su bloque
//   [data-agregar]            el botón de enviar: solo en la revisión
//
// Si al enviar la cantidad de un insumo no vale (0, negativa, algo que no es un número), su bloque
// está oculto y el navegador no puede señalar el campo: se abre ese insumo, el primero que no vale,
// y el navegador dice ahí por qué.
//
// Quitar un insumo lo saca del formulario y de la URL (la de la página y la del envío), así que
// si el servidor regresa la pantalla con un error ya no aparece. Si la regresa con bloques
// marcados con data-error (rebasan sin motivo), abre el primero; el error de arriba, si es solo del
// motivo que falta ([data-errores-de-la-captura][data-falta-motivo]), se quita al escribirlo.
//
// Para saber si a un insumo le falta el motivo compara lo tecleado con lo más que se agrega sin
// motivo, ya convertido a la unidad elegida (data-sin-motivo de su [data-en-unidad]), como
// capturas.js: nunca convierte. La validación que manda es la del servidor.
//
// Mejora progresiva: sin JavaScript, el paso 3 dice cuántos llegaron marcados y el paso 4 muestra
// todos los bloques apilados con el botón de agregar a la vista.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  function plural(n, uno, varios) {
    return n + " " + (n === 1 ? uno : varios);
  }

  // Paso 3: cuántos van marcados.

  document.querySelectorAll("form[data-marcar]").forEach(function (formulario) {
    var boton = formulario.querySelector("[data-continuar]");
    if (!boton) {
      return;
    }
    function contar() {
      var n = formulario.querySelectorAll("input[name=insumo]:checked").length;
      boton.textContent = n === 0 ? "Continuar" : "Continuar con " + plural(n, "insumo", "insumos");
    }
    formulario.addEventListener("change", contar);
    contar();
  });

  // Paso 4: uno por uno.

  function campo(bloque, nombre) {
    return bloque.querySelector("[name^=" + nombre + "-]");
  }

  function unidadElegida(bloque) {
    var selector = campo(bloque, "unidad");
    var opcion = selector ? selector.value : "";
    var unidades = bloque.querySelectorAll("[data-en-unidad]");
    for (var i = 0; i < unidades.length; i += 1) {
      if (unidades[i].dataset.opcion === opcion) {
        return unidades[i];
      }
    }
    return unidades[0] || null;
  }

  function estado(bloque) {
    var cantidad = campo(bloque, "cantidad");
    var motivo = campo(bloque, "motivo");
    var unidad = unidadElegida(bloque);
    var valor = cantidad ? cantidad.value.trim() : "";
    var tecleado = Number(valor);
    var rebasa =
      valor !== "" &&
      !isNaN(tecleado) &&
      unidad !== null &&
      tecleado > Number(unidad.dataset.sinMotivo);
    return {
      cantidad: valor,
      unidad: unidad ? unidad.dataset.nombre : "",
      faltaMotivo: rebasa && !(motivo && motivo.value.trim()),
    };
  }

  function sinInsumo(url, pk) {
    var direccion = new URL(url, window.location.href);
    var quedan = direccion.searchParams.getAll("insumo").filter(function (valor) {
      return valor !== pk;
    });
    direccion.searchParams.delete("insumo");
    quedan.forEach(function (valor) {
      direccion.searchParams.append("insumo", valor);
    });
    return direccion.pathname + direccion.search;
  }

  function preparar(formulario) {
    var bloques = Array.prototype.slice.call(formulario.querySelectorAll("[data-bloque]"));
    var nav = formulario.querySelector("[data-pasador-nav]");
    var revision = formulario.querySelector("[data-revision]");
    var agregar = formulario.querySelector("[data-agregar]");
    if (bloques.length < 2 || !nav || !revision || !agregar) {
      return; // Con un solo insumo la pantalla es la de siempre.
    }
    var cuenta = nav.querySelector("[data-pasador-cuenta]");
    var puntos = nav.querySelector("[data-pasador-puntos]");
    var lista = revision.querySelector("[data-revision-lista]");
    var faltaMotivo = formulario.querySelector("[data-errores-de-la-captura][data-falta-motivo]");
    var actual = 0; // el índice del bloque a la vista; bloques.length es la revisión

    function enRevision() {
      return actual >= bloques.length;
    }

    function dibujarPuntos() {
      puntos.textContent = "";
      bloques.concat([revision]).forEach(function (_, i) {
        var punto = document.createElement("li");
        var boton = document.createElement("button");
        boton.type = "button";
        boton.className = "pasador__punto";
        if (i < bloques.length) {
          var visto = estado(bloques[i]);
          var situacion = "sin cantidad";
          if (visto.faltaMotivo) {
            boton.classList.add("pasador__punto--falta");
            situacion = "falta el motivo";
          } else if (visto.cantidad !== "") {
            boton.classList.add("pasador__punto--lleno");
            situacion = "con cantidad";
          }
          // El estado también va en el nombre: el punto no lo dice solo con la tinta.
          boton.setAttribute("aria-label", bloques[i].dataset.nombre + ": " + situacion);
        } else {
          boton.setAttribute("aria-label", "Revisión");
          boton.classList.add("pasador__punto--revision");
        }
        if (i === actual) {
          boton.setAttribute("aria-current", "step");
        }
        boton.addEventListener("click", function () {
          ir(i);
        });
        punto.appendChild(boton);
        puntos.appendChild(punto);
      });
    }

    function dibujarRevision() {
      lista.textContent = "";
      var conCantidad = 0;
      bloques.forEach(function (bloque, i) {
        var visto = estado(bloque);
        var renglon = document.createElement("li");
        var boton = document.createElement("button");
        var nombre = document.createElement("span");
        var cuanto = document.createElement("span");
        boton.type = "button";
        boton.className = "revision__insumo";
        nombre.textContent = bloque.dataset.nombre;
        if (visto.cantidad === "") {
          cuanto.className = "tenue";
          cuanto.textContent = "Sin cantidad: no se agrega";
        } else {
          conCantidad += 1;
          cuanto.textContent = visto.cantidad + " " + visto.unidad;
        }
        boton.appendChild(nombre);
        boton.appendChild(cuanto);
        if (visto.faltaMotivo) {
          var falta = document.createElement("span");
          falta.className = "agotado revision__falta";
          falta.textContent = "Rebasa lo por requisitar: falta el motivo";
          boton.appendChild(falta);
        }
        boton.addEventListener("click", function () {
          ir(i);
        });
        renglon.appendChild(boton);
        lista.appendChild(renglon);
      });
      agregar.textContent =
        conCantidad > 1
          ? "Agregar " + plural(conCantidad, "insumo", "insumos")
          : "Agregar a la requisición";
    }

    function ir(i, alAbrir) {
      actual = Math.max(0, Math.min(i, bloques.length));
      bloques.forEach(function (bloque, k) {
        bloque.hidden = k !== actual;
        var anterior = bloque.querySelector("[data-anterior]");
        var siguiente = bloque.querySelector("[data-siguiente]");
        var quitar = bloque.querySelector("[data-quitar]");
        if (anterior) {
          anterior.hidden = k === 0;
        }
        if (siguiente) {
          siguiente.textContent = k === bloques.length - 1 ? "Revisar" : "Siguiente";
        }
        if (quitar) {
          quitar.hidden = bloques.length < 2;
        }
      });
      revision.hidden = !enRevision();
      agregar.hidden = !enRevision();
      cuenta.textContent = enRevision()
        ? "Revisión de " + plural(bloques.length, "insumo", "insumos")
        : "Insumo " + (actual + 1) + " de " + bloques.length;
      if (enRevision()) {
        dibujarRevision();
      }
      dibujarPuntos();
      if (alAbrir) {
        return; // Al abrir la página el foco se queda donde lo deja el navegador.
      }
      var titulo = enRevision()
        ? revision.querySelector("h2")
        : bloques[actual].querySelector("[tabindex='-1']");
      if (titulo) {
        titulo.focus({ preventScroll: true });
      }
      nav.scrollIntoView({ block: "nearest" });
    }

    function quitar(bloque) {
      var i = bloques.indexOf(bloque);
      if (i < 0 || bloques.length < 2) {
        return;
      }
      var pk = bloque.dataset.insumo;
      bloque.remove();
      bloques.splice(i, 1);
      var destino = formulario.getAttribute("action") || window.location.href;
      formulario.setAttribute("action", sinInsumo(destino, pk));
      try {
        window.history.replaceState(null, "", sinInsumo(window.location.href, pk));
      } catch (e) {
        // Sin historial no pasa nada: el envío ya va a la URL sin el insumo.
      }
      ir(Math.min(i, bloques.length - 1));
      alCambiar();
    }

    bloques.forEach(function (bloque) {
      var acciones = bloque.querySelector("[data-pasador-acciones]");
      if (acciones) {
        acciones.hidden = false;
      }
      bloque.querySelectorAll("[data-anterior]").forEach(function (boton) {
        boton.addEventListener("click", function () {
          ir(bloques.indexOf(bloque) - 1);
        });
      });
      bloque.querySelectorAll("[data-siguiente]").forEach(function (boton) {
        boton.addEventListener("click", function () {
          ir(bloques.indexOf(bloque) + 1);
        });
      });
      bloque.querySelectorAll("[data-quitar]").forEach(function (boton) {
        boton.addEventListener("click", function () {
          quitar(bloque);
        });
      });
    });

    // Enter en un campo pasa al siguiente insumo en vez de enviar sin pasar por la revisión.
    formulario.addEventListener("keydown", function (evento) {
      var objetivo = evento.target;
      if (evento.key !== "Enter" || enRevision() || objetivo.tagName !== "INPUT") {
        return;
      }
      evento.preventDefault();
      ir(actual + 1);
    });
    function alCambiar() {
      dibujarPuntos();
      if (faltaMotivo) {
        faltaMotivo.hidden = !bloques.some(function (bloque) {
          return estado(bloque).faltaMotivo;
        });
      }
    }
    formulario.addEventListener("input", alCambiar);
    formulario.addEventListener("change", alCambiar);

    // El navegador avisa en orden los campos que no valen y después señala el primero: a ese se le
    // abre su bloque, como en static/js/pedido-por-insumo.js.
    var atendido = false;
    formulario.addEventListener(
      "invalid",
      function (evento) {
        if (atendido) {
          return;
        }
        atendido = true;
        window.setTimeout(function () {
          atendido = false;
        }, 0);
        var bloque = evento.target.closest("[data-bloque]");
        if (bloque && bloque.hidden) {
          ir(bloques.indexOf(bloque));
        }
      },
      true
    );

    nav.hidden = false;
    formulario.classList.add("uno-por-uno");
    var conError = bloques.filter(function (bloque) {
      return bloque.hasAttribute("data-error");
    });
    ir(conError.length ? bloques.indexOf(conError[0]) : 0, true);
  }

  document.querySelectorAll("form[data-pasador]").forEach(preparar);
})();
