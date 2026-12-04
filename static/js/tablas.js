// Tablas con desplazamiento (.tabla): cuando una tabla no cabe, a lo ancho en el celular o a lo
// alto en el escritorio, su contenedor entra al orden del teclado (las flechas la recorren) y los
// lectores de pantalla lo anuncian como región con el título que lo antecede: el caption, el h1–h4
// o el summary más cercano hacia arriba.
//
// Mejora progresiva: sin JavaScript la tabla se recorre igual con el dedo o el ratón. Si deja de
// desbordar (otra ventana, otra orientación), quita lo que puso.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var ENCABEZADO = /^(H1|H2|H3|H4|SUMMARY)$/;

  function texto(nodo) {
    return nodo.textContent.replace(/\s+/g, " ").trim();
  }

  // El último encabezado dentro de un nodo, o el nodo mismo si lo es.
  function encabezadoEn(nodo) {
    if (ENCABEZADO.test(nodo.tagName)) {
      return nodo;
    }
    var dentro = nodo.querySelectorAll("h1, h2, h3, h4, summary");
    return dentro.length ? dentro[dentro.length - 1] : null;
  }

  function titulo(tabla) {
    var caption = tabla.querySelector("caption");
    if (caption && texto(caption)) {
      return texto(caption);
    }
    // Hacia arriba: los hermanos anteriores de la tabla y, si ahí no hay, los de su contenedor.
    for (var nodo = tabla; nodo && nodo.tagName !== "MAIN"; nodo = nodo.parentElement) {
      for (var anterior = nodo.previousElementSibling; anterior; anterior = anterior.previousElementSibling) {
        var encabezado = encabezadoEn(anterior);
        if (encabezado && texto(encabezado)) {
          return texto(encabezado);
        }
      }
    }
    return "";
  }

  function revisar(tabla) {
    var desborda =
      tabla.scrollWidth > tabla.clientWidth + 1 || tabla.scrollHeight > tabla.clientHeight + 1;
    if (!desborda) {
      tabla.removeAttribute("tabindex");
      tabla.removeAttribute("role");
      tabla.removeAttribute("aria-label");
      return;
    }
    tabla.tabIndex = 0;
    var nombre = titulo(tabla);
    if (nombre) {
      tabla.setAttribute("role", "region");
      tabla.setAttribute("aria-label", nombre);
    }
  }

  var tablas = document.querySelectorAll(".tabla");

  if (typeof ResizeObserver === "function") {
    // Observa el contenedor y la tabla: el primero cambia con la ventana, la segunda con su contenido.
    var observador = new ResizeObserver(function (cambios) {
      cambios.forEach(function (cambio) {
        var tabla = cambio.target.closest(".tabla");
        if (tabla) {
          revisar(tabla);
        }
      });
    });
    tablas.forEach(function (tabla) {
      observador.observe(tabla);
      var interna = tabla.querySelector("table");
      if (interna) {
        observador.observe(interna);
      }
    });
  } else {
    tablas.forEach(revisar);
    window.addEventListener("resize", function () {
      tablas.forEach(revisar);
    });
  }
})();
