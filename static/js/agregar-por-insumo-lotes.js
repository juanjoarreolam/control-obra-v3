// «Agregar por insumo», paso 2 (compras/agregar_por_insumo_lotes.html): el formulario
// [data-lotes-por-insumo], con las casillas de los lotes (name="lote"), de los presupuestos sin
// lotes (name="presupuesto") y de «Fuera de los lotes» de un presupuesto con lotes (name="fuera"),
// que cuenta como un lote.
//
//   [data-marcar-todos]  «Marcar o desmarcar todos»: marca todas las casillas o, si ya lo están
//                        todas, las desmarca
//   [data-marcar-grupo]  en la banda de cada grupo [data-grupo]: lo mismo con los lotes del grupo
//   [data-marcados]      cuántos lotes van marcados («3 lotes marcados»), con «Fuera de los lotes»
//
// Mejora progresiva: los botones llegan ocultos y este script los muestra; sin JavaScript se marca
// cada casilla y se continúa igual.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  function lista(ambito, selector) {
    return Array.prototype.slice.call(ambito.querySelectorAll(selector));
  }

  function preparar(formulario) {
    var contador = formulario.querySelector("[data-marcados]");

    function suyas(boton) {
      if (boton.hasAttribute("data-marcar-todos")) {
        return lista(
          formulario,
          'input[name="lote"], input[name="fuera"], input[name="presupuesto"]'
        );
      }
      return lista(boton.closest("[data-grupo]"), 'input[name="lote"], input[name="fuera"]');
    }

    function contar() {
      if (!contador) {
        return;
      }
      var n = lista(formulario, 'input[name="lote"], input[name="fuera"]').filter(function (casilla) {
        return casilla.checked;
      }).length;
      contador.textContent = n + (n === 1 ? " lote marcado" : " lotes marcados");
    }

    lista(formulario, "[data-marcar-todos], [data-marcar-grupo]").forEach(function (boton) {
      boton.hidden = false;
      boton.addEventListener("click", function () {
        var casillas = suyas(boton);
        var marcar = !casillas.every(function (casilla) {
          return casilla.checked;
        });
        casillas.forEach(function (casilla) {
          casilla.checked = marcar;
        });
        contar();
      });
    });
    formulario.addEventListener("change", contar);
    // Al volver con «Atrás», el navegador puede devolver las casillas como se dejaron.
    window.addEventListener("pageshow", contar);
    contar();
  }

  document.querySelectorAll("form[data-lotes-por-insumo]").forEach(preparar);
})();
