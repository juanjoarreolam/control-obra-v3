// «Agregar por insumo», paso 1 (compras/agregar_por_insumo.html): un formulario con
// data-por-insumo y la lista [data-lista-de-insumos], una fila [data-insumo] por insumo con su
// casilla, su [data-descripcion] y su [data-clave].
//
//   [data-filtro-de-insumos]  el filtro «Clave o descripción» ([data-filtro]): deja a la vista
//                             las filas cuya clave o descripción lo contienen (sin distinguir
//                             mayúsculas ni acentos, static/js/para-comparar.js) y las ya
//                             marcadas
//   [data-marcados]           cuántos van marcados («2 insumos marcados»)
//
// Mejora progresiva: sin JavaScript el filtro no se muestra y la lista sale completa.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  // Sin mayúsculas ni acentos (static/js/para-comparar.js).
  var normal = window.paraComparar;

  function preparar(formulario) {
    var lista = formulario.querySelector("[data-lista-de-insumos]");
    if (!lista) {
      return;
    }
    var filas = Array.prototype.slice.call(lista.querySelectorAll("[data-insumo]"));
    var caja = formulario.querySelector("[data-filtro-de-insumos]");
    var filtro = caja ? caja.querySelector("[data-filtro]") : null;
    var contador = formulario.querySelector("[data-marcados]");

    function casilla(fila) {
      return fila.querySelector("input[type=checkbox]");
    }

    function texto(fila, marca) {
      var elemento = fila.querySelector(marca);
      return elemento ? elemento.textContent : "";
    }

    var buscable = filas.map(function (fila) {
      return normal(texto(fila, "[data-descripcion]") + " " + texto(fila, "[data-clave]"));
    });

    function filtrar() {
      var buscado = filtro ? normal(filtro.value) : "";
      filas.forEach(function (fila, i) {
        fila.hidden = buscado !== "" && !casilla(fila).checked && buscable[i].indexOf(buscado) < 0;
      });
    }

    function contar() {
      if (!contador) {
        return;
      }
      var n = filas.filter(function (fila) {
        return casilla(fila).checked;
      }).length;
      contador.textContent = n + (n === 1 ? " insumo marcado" : " insumos marcados");
    }

    if (filtro) {
      caja.hidden = false;
      filtro.addEventListener("input", filtrar);
      // Enter en el filtro no envía el formulario: solo filtra.
      filtro.addEventListener("keydown", function (evento) {
        if (evento.key === "Enter") {
          evento.preventDefault();
        }
      });
    }
    lista.addEventListener("change", contar);
    filtrar();
    contar();
  }

  document.querySelectorAll("form[data-por-insumo]").forEach(preparar);
})();
