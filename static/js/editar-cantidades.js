// «Editar cantidades» de la requisición sin enviar por insumo (compras/requisicion.html), con
// JavaScript. Sin él todo funciona con enlaces y un envío; esto solo ayuda:
//
// - El resumen en vivo junto a «Guardar este insumo» ([data-resumen]): cuántas cantidades cambian
//   y cuántos renglones se quitan. Cada campo de cantidad trae lo que tiene hoy su renglón
//   (data-original); el que cambió lleva la clase por-insumo__cambiado.
// - «Editar cantidades», «Cancelar», el lote y la vista se cambian sin recargar: se pide la misma
//   pantalla del enlace y se cambia el detalle del insumo ([data-detalle]) y las vistas
//   ([data-vistas]). Al cambiar de lote o de vista mientras se edita, lo escrito en los campos que
//   ya no se ven viaja en campos ocultos del formulario: el resumen los cuenta y «Guardar este
//   insumo» los guarda junto con los demás, también la unidad elegida en el selector del insumo.
//   «Cancelar» lo deja todo como estaba. Tras cada cambio avisa con «por-insumo:edicion» en el
//   documento: static/js/unidad-al-editar.js atiende el formulario nuevo.
// - Al enviar, solo viajan los campos que cambiaron (otra cifra, o la misma en otra unidad): el
//   envío no pisa lo que otro cambió en los demás. La misma unidad de compra es nombre y factor:
//   el campo del renglón que va en la unidad elegida con otro nombre o factor que los de hoy
//   (data-no-es-la-de-hoy) también viaja, con lo que pinta, para que se guarde lo mismo que sin
//   JavaScript. Un campo que la unidad vació (required) detiene el envío hasta que se escriba su
//   cantidad. Un envío que ya se detuvo (mientras se convierte la unidad,
//   static/js/convertir-cantidades.js) no apaga nada: se sigue escribiendo y se envía después.
//
// Archivo estático y sin nada en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  if (!document.querySelector("[data-detalle]")) {
    return;
  }

  var CAMPOS = "input[data-original]";

  function todos(selector, dentro) {
    return Array.prototype.slice.call((dentro || document).querySelectorAll(selector));
  }

  // Lo escrito se lee como el servidor (static/js/cantidad-escrita.js). «Quitado» si se vació o
  // dice 0; «cambiado» si dice otra cantidad, algo que no es cifra o una negativa (el servidor dirá
  // por qué no se guarda: nunca es un renglón quitado), o si va en otra unidad que la de su renglón
  // (data-en y data-unidad, de static/js/unidad-al-editar.js): la misma cifra en otra unidad es
  // otra cantidad, también en la de hoy de la suya si su renglón va en ella con otro nombre o
  // factor (data-no-es-la-de-hoy) y se eligió en el selector (`laElegida`; la misma regla que
  // static/js/unidad-al-editar.js). Si no, sin cambio («2.0» donde decía 2, «1,000» donde decía
  // 1000). El que la unidad vació porque no se convierte (required) no se quita: falta escribirlo.
  function comoQuedo(campo) {
    var escrito = campo.value.trim();
    if (escrito === "" && campo.required) return "cambiado";
    if (escrito === "") return "quitado";
    var cantidad = window.cantidadEscrita(escrito);
    if (!cantidad || cantidad.entero < BigInt(0)) return "cambiado";
    if (cantidad.entero === BigInt(0)) return "quitado";
    if (cantidad.numero !== Number(campo.dataset.original)) return "cambiado";
    if (campo.dataset.en !== undefined && campo.dataset.en !== campo.dataset.unidad) {
      return "cambiado";
    }
    if (campo.dataset.noEsLaDeHoy !== undefined && laElegida(campo.form) === campo.dataset.unidad) {
      return "cambiado";
    }
    return "igual";
  }

  // La opción elegida en el selector de unidad de `formulario` («La de cada renglón» es "cada"),
  // si es otra que la de arranque (unidad_al_abrir); null si no se tocó. Elegida una unidad, cada
  // renglón pasa a ella con el nombre y el factor de hoy.
  function laElegida(formulario) {
    var unidad = formulario && formulario.querySelector('select[name="unidad"]');
    var alAbrir = formulario && formulario.querySelector('[name="unidad_al_abrir"]');
    if (!unidad || (alAbrir && alAbrir.value === unidad.value)) return null;
    return unidad.value;
  }

  function dicho(cambiados, quitados) {
    var partes = [];
    if (cambiados) {
      partes.push(cambiados + (cambiados === 1 ? " cantidad cambiada" : " cantidades cambiadas"));
    }
    if (quitados) {
      partes.push(quitados + (quitados === 1 ? " renglón quitado" : " renglones quitados"));
    }
    return partes.length ? partes.join(" · ") : "Sin cambios";
  }

  function contar() {
    var formulario = document.querySelector("[data-edicion]");
    var resumen = formulario && formulario.querySelector("[data-resumen]");
    if (!resumen) return;
    var cambiados = 0;
    var quitados = 0;
    todos(CAMPOS, formulario).forEach(function (campo) {
      var como = comoQuedo(campo);
      if (como === "cambiado") cambiados += 1;
      if (como === "quitado") quitados += 1;
      campo.classList.toggle("por-insumo__cambiado", como !== "igual");
    });
    resumen.textContent = dicho(cambiados, quitados);
    resumen.hidden = false;
  }

  var NADA = { campos: {}, motivo: null, unidad: null };

  function rotuloDe(campo) {
    return campo.parentNode.querySelector("[data-unidad-del-campo]");
  }

  // Lo escrito en el formulario de hoy: de cada campo que cambió, su nombre → lo que dice, lo que
  // tiene su renglón, en qué unidad va (data-en, de static/js/unidad-al-editar.js) y su rótulo; el
  // motivo y, si se eligió otra que la de arranque (unidad_al_abrir), la unidad. El que la unidad
  // vació y sigue vacío no viaja: el formulario nuevo lo trae con lo suyo y, si la unidad se
  // eligió, unidad-al-editar.js lo vacía de nuevo.
  function loEscrito() {
    var formulario = document.querySelector("[data-edicion]");
    var escrito = { campos: {}, motivo: null, unidad: null };
    if (!formulario) return escrito;
    todos(CAMPOS, formulario).forEach(function (campo) {
      if (comoQuedo(campo) === "igual") return;
      if (campo.required && campo.value.trim() === "") return;
      var rotulo = rotuloDe(campo);
      escrito.campos[campo.name] = {
        valor: campo.value,
        original: campo.dataset.original,
        unidad: campo.dataset.unidad,
        cabeEnOpus: campo.dataset.cabeEnOpus,
        yaNoAplica: campo.dataset.yaNoAplica,
        noEsLaDeHoy: campo.dataset.noEsLaDeHoy,
        en: campo.dataset.en,
        rotulo: rotulo ? rotulo.textContent : null,
        suya: rotulo ? rotulo.dataset.suya : undefined,
      };
    });
    var motivo = formulario.querySelector('[name="motivo"]');
    if (motivo) escrito.motivo = motivo.value;
    escrito.unidad = laElegida(formulario);
    return escrito;
  }

  // Lo escrito, en el formulario nuevo: en su campo si se ve; si no, en uno oculto, en su <span>
  // con su rótulo escondido: unidad-al-editar.js también lo convierte y lo nombra.
  function devolver(escrito) {
    var formulario = document.querySelector("[data-edicion]");
    if (!formulario) return;
    Object.keys(escrito.campos).forEach(function (nombre) {
      var lo = escrito.campos[nombre];
      var campo = formulario.querySelector('[name="' + nombre + '"]');
      if (!campo) {
        var caja = document.createElement("span");
        caja.hidden = true;
        campo = document.createElement("input");
        campo.type = "hidden";
        campo.name = nombre;
        campo.dataset.original = lo.original;
        if (lo.unidad !== undefined) campo.dataset.unidad = lo.unidad;
        if (lo.cabeEnOpus !== undefined) campo.dataset.cabeEnOpus = lo.cabeEnOpus;
        if (lo.yaNoAplica !== undefined) campo.dataset.yaNoAplica = lo.yaNoAplica;
        if (lo.noEsLaDeHoy !== undefined) campo.dataset.noEsLaDeHoy = lo.noEsLaDeHoy;
        caja.appendChild(campo);
        if (lo.rotulo !== null) {
          var escondido = document.createElement("span");
          escondido.dataset.unidadDelCampo = "";
          if (lo.suya !== undefined) escondido.dataset.suya = lo.suya;
          caja.appendChild(escondido);
        }
        formulario.appendChild(caja);
      }
      campo.value = lo.valor;
      if (lo.en !== undefined) campo.dataset.en = lo.en;
      var rotulo = rotuloDe(campo);
      if (rotulo && lo.rotulo !== null) rotulo.textContent = lo.rotulo;
    });
    var motivo = formulario.querySelector('[name="motivo"]');
    if (motivo && escrito.motivo !== null) motivo.value = escrito.motivo;
  }

  // La unidad elegida, en el selector nuevo: unidad-al-editar.js convierte los campos que llegaron
  // en la de arranque (los conservados ya van en ella).
  function devolverLaUnidad(escrito) {
    var unidad = document.querySelector('[data-edicion] select[name="unidad"]');
    if (!unidad || escrito.unidad === null || unidad.value === escrito.unidad) return;
    var hay = Array.prototype.some.call(unidad.options, function (opcion) {
      return opcion.value === escrito.unidad;
    });
    if (!hay) return;
    unidad.value = escrito.unidad;
    unidad.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function cambiar(selector, nuevo) {
    var hoy = document.querySelector(selector);
    var otro = nuevo.querySelector(selector);
    if (hoy && otro) hoy.replaceWith(document.importNode(otro, true));
  }

  var ultima = 0;

  // Va a `url` sin recargar: pide su pantalla y cambia el detalle y las vistas. `conservar`: lo
  // escrito sigue en el formulario nuevo, también lo que se escribió mientras llegaba. Con otro clic
  // antes de que llegue, solo cuenta el último: una respuesta vieja no pisa a la nueva. Si algo
  // falla, va de la manera de siempre.
  function ir(url, conservar) {
    ultima += 1;
    var esta = ultima;
    fetch(url, { credentials: "same-origin", headers: { Accept: "text/html" } })
      .then(function (respuesta) {
        if (!respuesta.ok || respuesta.redirected) throw new Error(respuesta.url);
        return respuesta.text();
      })
      .then(function (texto) {
        if (esta !== ultima) return;
        var nuevo = new DOMParser().parseFromString(texto, "text/html");
        if (!nuevo.querySelector("[data-detalle]")) throw new Error(url);
        var escrito = conservar ? loEscrito() : NADA;
        cambiar("[data-detalle]", nuevo);
        cambiar("[data-vistas]", nuevo);
        history.replaceState(null, "", url);
        devolver(escrito);
        document.dispatchEvent(new Event("por-insumo:edicion"));
        devolverLaUnidad(escrito);
        contar();
      })
      .catch(function () {
        if (esta !== ultima) return;
        window.location.href = url;
      });
  }

  document.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) {
      return;
    }
    var enlace = e.target.closest(
      "[data-editar-insumo], [data-cancelar-edicion], [data-lotes] a, [data-vistas] a"
    );
    if (!enlace || !enlace.href) return;
    var seEdita = !!document.querySelector("[data-edicion]");
    var esDeEdicion = enlace.matches("[data-editar-insumo], [data-cancelar-edicion]");
    // Leyendo, el lote y la vista se cambian como siempre. Tras «Cancelar» no hay formulario al
    // que devolver lo escrito: se descarta.
    if (!esDeEdicion && !seEdita) return;
    e.preventDefault();
    ir(enlace.href, seEdita);
  });

  document.addEventListener("input", function (e) {
    if (e.target.closest("[data-edicion]")) contar();
  });

  // Elegir la unidad cambia lo que cuenta como cambiado aunque ningún campo cambie de cifra ni de
  // unidad (data-no-es-la-de-hoy).
  document.addEventListener("change", function (e) {
    if (e.target.matches('[data-edicion] select[name="unidad"]')) contar();
  });

  // Solo viaja lo que cambió. Si la unidad vació un campo (no se convierte) y sigue vacío, no se
  // envía: el campo pide su cantidad. (El formulario lleva novalidate: las cantidades mal escritas
  // las dice el servidor.)
  document.addEventListener("submit", function (e) {
    if (e.defaultPrevented || !e.target.matches("[data-edicion]")) return;
    var falta = todos("input[required]", e.target).filter(function (campo) {
      return campo.value.trim() === "";
    });
    if (falta.length) {
      e.preventDefault();
      falta[0].reportValidity();
      return;
    }
    todos(CAMPOS, e.target).forEach(function (campo) {
      campo.disabled = comoQuedo(campo) === "igual";
    });
  });

  // De vuelta con «Atrás», los campos apagados al enviar se encienden.
  window.addEventListener("pageshow", function () {
    todos(CAMPOS).forEach(function (campo) {
      campo.disabled = false;
    });
    contar();
  });

  contar();
})();
