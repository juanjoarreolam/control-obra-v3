// La hoja de avance en el celular (#27 de la spec #20; ADR 0031): por debajo de 64rem la rejilla
// que pinta el servidor (avance/templates/avance/hoja.html y _fila.html) es una lista de una línea
// por partida (el CSS de static/css/app.css, «Lista del celular»), y este script la captura:
//
// - Tocar una partida capturable abre el panel inferior (avance/_hoja_inferior.html) con su nombre,
//   lo que llevaba, los atajos, el campo y el interruptor «Cantidad | %» (solo con medida). Abre sin
//   teclado: el foco va al nombre; el teclado sale solo al tocar el campo, que se selecciona entero.
// - Lo que se escribe va al «Hoy» de su renglón (rejillaDeAvance.poner, de rejilla-de-avance.js):
//   es lo que se manda y lo que cuenta el panel de envío. El % en vivo y su aviso salen de leer ese
//   renglón con la regla del servidor (avanceEscrito, de avance-en-vivo.js). Vacío es sin cambio.
// - Los atajos ponen el % exacto; con medida, en la cantidad que da justo ese %
//   (avanceEscrito.cantidadDe). El interruptor convierte lo escrito sin cambiar el % que resulta.
// - «Siguiente partida ›» (y Enter en el campo, que deja el campo de la siguiente enfocado) recorre
//   las capturables del grupo; en la última, «Seguir con <grupo> ›»; en la última de la hoja,
//   «Listo». «‹» regresa. La partida que se abre queda a la vista arriba del panel.
// - Con el teclado abierto (window.visualViewport), el panel sube al área que este deja.
// - Cerrar (×, el fondo o Escape) conserva lo capturado y regresa el foco a su renglón, que dice
//   su % nuevo y lo capturado. Abierto es modal: el tabulador da la vuelta dentro del panel.
// - «Seleccionar varias» enseña las casillas: tocar un renglón lo marca. «Listo» quita la selección.
// - «Motivo y fotos» guarda el motivo y las fotos del panel de envío hasta que se abren o hacen falta.
//
// La página la carga después de rejilla-de-avance.js. Archivo estático y sin nada en línea: lo exige
// la CSP (config/settings.py).
(function () {
  "use strict";

  var rejilla = window.rejillaDeAvance;
  var escrito = window.avanceEscrito;
  var formulario = document.querySelector("[data-rejilla-de-avance]");
  var hoja = formulario && formulario.querySelector("[data-hoja-inferior]");
  if (!rejilla || !escrito || !hoja) {
    return;
  }
  var CANTIDAD = "cantidad";
  var PORCENTAJE = "porcentaje";
  var anchoDeCelular = window.matchMedia("(max-width: 63.99rem)");
  var filas = rejilla.filas;
  var panel = hoja.querySelector("[data-hoja-panel]");
  var el = {};
  [
    "grupo",
    "posicion",
    "nombre",
    "llevaba",
    "derivada",
    "completo",
    "nombre-completo",
    "historial",
    "valor",
    "sufijo",
    "rotulo",
    "modo",
    "en-vivo",
    "aviso",
    "anterior",
    "siguiente",
  ].forEach(function (cual) {
    el[cual] = panel.querySelector("[data-hoja-" + cual + "]");
  });
  var atajos = Array.prototype.slice.call(panel.querySelectorAll("[data-atajo]"));
  var modos = Array.prototype.slice.call(panel.querySelectorAll("[data-hoja-en]"));
  var actual = null;
  var seleccionando = false;

  function plural(n, una, varias) {
    return n === 1 ? una : varias;
  }

  function crear(etiqueta, atributos, texto) {
    var nuevo = document.createElement(etiqueta);
    Object.keys(atributos || {}).forEach(function (nombre) {
      nuevo.setAttribute(nombre, atributos[nombre]);
    });
    if (texto) {
      nuevo.textContent = texto;
    }
    return nuevo;
  }

  // ── Lo que se lee de un renglón ──

  function razon(fila) {
    var texto = fila.campos[fila.en].value.trim();
    var por = escrito.porQue(texto, fila.en);
    if (por === "negativa") {
      return "La cantidad no puede ser negativa.";
    }
    if (por === "cifras") {
      return "La cantidad no cabe: lleva a lo más 18 cifras enteras.";
    }
    if (por === "decimales") {
      return "Lleva más de 6 decimales: es lo más que se guarda.";
    }
    if (por === "entero") {
      return "El % es entero: sin decimales.";
    }
    if (por === "fuera") {
      return "El % va de 0 a 100.";
    }
    return fila.en === CANTIDAD
      ? "No es un número: escríbelo como 18 o 1,234.5."
      : "No es un número: escribe un % entero de 0 a 100.";
  }

  // Lo capturado como se lee: «18.4 M2 · 46 %», o «50 %» sin medida; vacío si no hay nada.
  function lectura(fila) {
    var estado = fila.estado;
    if (estado.vacio || estado.invalido) {
      return "";
    }
    var porcentaje = estado.porcentaje + " %";
    if (!fila.total) {
      return porcentaje;
    }
    var cantidad =
      fila.en === CANTIDAD
        ? escrito.vista(fila.campos[CANTIDAD].value)
        : escrito.cantidadDe(estado.porcentaje, fila.total);
    return cantidad + " " + fila.unidad + " · " + porcentaje;
  }

  // ── La lista ──

  filas.forEach(function (fila) {
    var th = fila.tr.querySelector("th");
    var corto = th.querySelector("[data-corto]");
    var paso = th.querySelector("[data-corto-paso]");
    var liga = th.querySelector("a[data-nombre]");
    var llevaba = corto.querySelector("[data-corto-llevaba]");
    var boton = crear("button", { type: "button", class: "renglon-corto__abrir", "data-abrir": "" });
    th.insertBefore(boton, corto);
    boton.appendChild(corto);
    boton.appendChild(paso);
    var hoy = crear("span", { class: "renglon-corto__hoy", "data-corto-hoy": "" }, "Hoy: ");
    var valor = crear("span", { "data-corto-valor": "" });
    hoy.appendChild(valor);
    hoy.hidden = true;
    corto.appendChild(hoy);
    fila.lista = {
      boton: boton,
      paso: paso,
      hoy: hoy,
      valor: valor,
      nombre: corto.querySelector("[data-corto-nombre]").textContent.trim(),
      llevaba: llevaba ? llevaba.textContent.trim() : "",
      derivada: !!corto.querySelector("[data-corto-derivada]"),
      historial: liga ? liga.getAttribute("href") : "",
    };
    boton.addEventListener("click", function () {
      if (seleccionando) {
        fila.marca.click();
      } else {
        abrir(fila, false);
      }
    });
  });
  if (!filas.length) {
    return;
  }

  function enLaLista(fila) {
    var estado = fila.estado;
    var lista = fila.lista;
    lista.paso.textContent =
      (estado.porcentaje === undefined ? fila.tenia : estado.porcentaje) + " %";
    lista.hoy.hidden = !!estado.vacio;
    lista.valor.textContent = estado.invalido ? razon(fila) : lectura(fila);
  }

  rejilla.oir(function (fila) {
    if (fila.lista) {
      enLaLista(fila);
    }
    if (fila === actual) {
      pintar();
    }
  });

  // ── El panel ──

  function delGrupo(fila) {
    return filas.filter(function (otra) {
      return otra.grupo === fila.grupo;
    });
  }

  function aviso(fila) {
    var estado = fila.estado;
    el.aviso.textContent = "";
    el.aviso.className = "hoja-inferior__aviso";
    if (estado.vacio) {
      el.aviso.textContent = "Vacío: sin cambio.";
      return;
    }
    if (estado.invalido) {
      el.aviso.textContent = razon(fila);
      el.aviso.classList.add("hoja-inferior__aviso--invalido");
      return;
    }
    if (!estado.cambia) {
      el.aviso.textContent = "sigue en " + fila.tenia + " %: no hay cambio que registrar";
      return;
    }
    if (estado.baja) {
      var puntos = fila.tenia - estado.porcentaje;
      el.aviso.textContent =
        "Baja " + puntos + " " + plural(puntos, "punto", "puntos") + ", de " + fila.tenia +
        " a " + estado.porcentaje + " %: pide motivo.";
      el.aviso.classList.add("hoja-inferior__aviso--baja");
      return;
    }
    el.aviso.textContent =
      "Sube de " + fila.tenia + " a " + estado.porcentaje + " %: pide de 1 a " +
      rejilla.maximoDeFotos + " fotos.";
    el.aviso.classList.add("hoja-inferior__aviso--sube");
    if (estado.excede) {
      el.aviso.appendChild(document.createTextNode(" "));
      el.aviso.appendChild(
        crear(
          "span",
          { class: "etiqueta etiqueta--de-mas", "data-de-mas": "" },
          "más de lo presupuestado (" + fila.vista + " " + fila.unidad + ")"
        )
      );
    }
  }

  function pintar() {
    var fila = actual;
    var estado = fila.estado;
    var suyas = delGrupo(fila);
    var i = filas.indexOf(fila);
    var despues = filas[i + 1];
    el.grupo.textContent = fila.grupo.dataset.grupo || "";
    el.posicion.textContent = suyas.indexOf(fila) + 1 + " de " + suyas.length;
    el.nombre.textContent = fila.lista.nombre;
    el.llevaba.textContent =
      "Llevaba " +
      (fila.lista.llevaba ? fila.lista.llevaba.replace(/^Llevaba /, "") + " · " : "") +
      fila.tenia + " %";
    el.derivada.hidden = !fila.lista.derivada;
    el["nombre-completo"].textContent = fila.nombre;
    el.historial.setAttribute("href", fila.lista.historial);
    el.modo.hidden = !fila.total;
    modos.forEach(function (boton) {
      boton.setAttribute("aria-pressed", String(boton.dataset.hojaEn === fila.en));
    });
    var texto = fila.campos[fila.en].value;
    if (el.valor.value !== texto) {
      el.valor.value = texto;
    }
    el.valor.setAttribute("inputmode", fila.en === CANTIDAD ? "decimal" : "numeric");
    el.sufijo.textContent = fila.en === CANTIDAD ? fila.unidad : "%";
    el.rotulo.textContent =
      fila.en === CANTIDAD
        ? "Cantidad acumulada hecha, en " + fila.unidad
        : "Avance en % entero de 0 a 100";
    el["en-vivo"].textContent = lectura(fila);
    aviso(fila);
    atajos.forEach(function (boton) {
      var marcado =
        !estado.vacio && !estado.invalido && estado.porcentaje === Number(boton.dataset.atajo);
      boton.setAttribute("aria-pressed", String(marcado));
    });
    el.anterior.disabled = i === 0;
    if (!despues) {
      el.siguiente.textContent = "Listo";
    } else if (despues.grupo !== fila.grupo) {
      el.siguiente.textContent = "Seguir con " + despues.grupo.dataset.grupo + " ›";
    } else {
      el.siguiente.textContent = "Siguiente partida ›";
    }
  }

  // El panel, en el área que deja el teclado; y lo que mide, para que la lista se pueda recorrer
  // hasta su última partida arriba de él.
  function acomodar() {
    if (hoja.hidden) {
      return;
    }
    var area = window.visualViewport;
    var alto = area ? area.height : window.innerHeight;
    var tapa = area ? Math.max(0, window.innerHeight - alto - area.offsetTop) : 0;
    panel.style.bottom = tapa + "px";
    panel.style.maxHeight = alto + "px";
    hoja.classList.toggle("hoja-inferior--teclado", tapa > 0);
    document.documentElement.style.setProperty("--alto-de-la-hoja", panel.offsetHeight + "px");
  }

  // El renglón de la partida abierta, a la vista arriba del panel y debajo de la barra de arriba.
  function aLaVista(fila) {
    var caja = fila.tr.getBoundingClientRect();
    var tope = panel.getBoundingClientRect().top - 8;
    var arriba = parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0;
    if (caja.bottom > tope) {
      window.scrollBy({ top: caja.bottom - tope, left: 0, behavior: "instant" });
    } else if (caja.top < arriba) {
      window.scrollBy({ top: caja.top - arriba, left: 0, behavior: "instant" });
    }
  }

  function abrir(fila, conElCampo) {
    actual = fila;
    hoja.hidden = false;
    document.documentElement.classList.add("con-hoja-inferior");
    el.completo.open = false;
    pintar();
    acomodar();
    if (conElCampo) {
      el.valor.focus({ preventScroll: true });
      el.valor.select();
    } else {
      el.nombre.focus({ preventScroll: true });
    }
    aLaVista(fila);
  }

  function cerrar() {
    if (!actual) {
      return;
    }
    var fila = actual;
    actual = null;
    hoja.hidden = true;
    hoja.classList.remove("hoja-inferior--teclado");
    document.documentElement.classList.remove("con-hoja-inferior");
    fila.lista.boton.focus({ preventScroll: true });
  }

  function pasar(conElCampo) {
    var despues = filas[filas.indexOf(actual) + 1];
    if (despues) {
      abrir(despues, conElCampo);
    } else {
      cerrar();
    }
  }

  el.valor.addEventListener("input", function () {
    rejilla.poner(actual, actual.en, el.valor.value);
  });

  // Tocar el campo lo deja seleccionado entero, para escribir encima.
  var porSeleccionar = false;
  el.valor.addEventListener("focus", function () {
    el.valor.select();
    porSeleccionar = true;
  });
  el.valor.addEventListener("click", function () {
    if (porSeleccionar) {
      el.valor.select();
      porSeleccionar = false;
    }
  });

  el.valor.addEventListener("keydown", function (evento) {
    if (evento.key === "Enter") {
      evento.preventDefault();
      pasar(true);
    }
  });

  atajos.forEach(function (boton) {
    boton.addEventListener("click", function () {
      var porcentaje = Number(boton.dataset.atajo);
      var conCantidad = actual.en === CANTIDAD;
      rejilla.poner(
        actual,
        actual.en,
        conCantidad ? escrito.cantidadDe(porcentaje, actual.total) : String(porcentaje)
      );
    });
  });

  // Cambiar en qué se escribe convierte lo escrito: el % que resulta es el mismo.
  modos.forEach(function (boton) {
    boton.addEventListener("click", function () {
      var a = boton.dataset.hojaEn;
      var fila = actual;
      if (a === fila.en || !fila.total) {
        return;
      }
      var estado = fila.estado;
      var texto = "";
      if (!estado.vacio && !estado.invalido) {
        texto =
          a === PORCENTAJE
            ? String(estado.porcentaje)
            : escrito.cantidadDe(estado.porcentaje, fila.total);
      }
      rejilla.poner(fila, a, texto);
    });
  });

  el.siguiente.addEventListener("click", function () {
    pasar(false);
  });
  el.anterior.addEventListener("click", function () {
    var antes = filas[filas.indexOf(actual) - 1];
    if (antes) {
      abrir(antes, false);
    }
  });
  hoja.querySelectorAll("[data-cerrar-hoja]").forEach(function (boton) {
    boton.addEventListener("click", cerrar);
  });
  // Los controles del panel que el tabulador alcanza ahora: sin los escondidos ni los de un
  // plegable cerrado.
  function enfocables() {
    var todos = panel.querySelectorAll("button, input, summary, a[href]");
    return Array.prototype.filter.call(todos, function (uno) {
      return !uno.disabled && uno.getClientRects().length > 0;
    });
  }

  hoja.addEventListener("keydown", function (evento) {
    if (evento.key === "Escape") {
      cerrar();
      return;
    }
    // Modal (aria-modal): Tab y Mayús+Tab dan la vuelta en las orillas del panel.
    var todos = evento.key === "Tab" ? enfocables() : [];
    if (!todos.length) {
      return;
    }
    var primero = todos[0];
    var ultimo = todos[todos.length - 1];
    if (evento.shiftKey && document.activeElement === primero) {
      ultimo.focus();
      evento.preventDefault();
    } else if (!evento.shiftKey && document.activeElement === ultimo) {
      primero.focus();
      evento.preventDefault();
    }
  });

  if (window.visualViewport) {
    window.visualViewport.addEventListener("resize", acomodar);
    window.visualViewport.addEventListener("scroll", acomodar);
  }
  window.addEventListener("resize", acomodar);

  // ── Seleccionar varias ──

  var seleccionar = formulario.querySelector("[data-seleccionar-varias]");

  function alSeleccionar(si) {
    seleccionando = si;
    formulario.classList.toggle("hoja-de-avance--seleccionando", si);
    seleccionar.setAttribute("aria-pressed", String(si));
    seleccionar.textContent = si ? "Listo" : "Seleccionar varias";
    if (!si) {
      filas.forEach(function (fila) {
        fila.marca.checked = false;
      });
      rejilla.contarMarcadas();
    }
  }

  // aria-pressed lo pone el script: sin él, el botón ni se ve y la hoja no lleva botones de paso.
  seleccionar.setAttribute("aria-pressed", "false");
  seleccionar.addEventListener("click", function () {
    alSeleccionar(!seleccionando);
  });

  // ── Motivo y fotos ──

  var envio = formulario.querySelector("[data-envio]");
  var motivoYFotos = envio.querySelector("[data-motivo-y-fotos]");
  var plegables = Array.prototype.slice.call(envio.querySelectorAll("[data-plegable]"));

  // Se ven mientras alguno de los dos esté abierto (el CSS, con :has): así, si el envío abre el
  // motivo o las fotos porque faltan, quedan a la vista al momento, y el foco llega al motivo.
  function alguno() {
    return plegables.some(function (plegable) {
      return plegable.open;
    });
  }

  function decirSiSeVen() {
    motivoYFotos.setAttribute("aria-expanded", String(alguno()));
  }

  motivoYFotos.hidden = false;
  motivoYFotos.addEventListener("click", function () {
    var abrirlos = !alguno();
    plegables.forEach(function (plegable) {
      plegable.open = abrirlos;
    });
    decirSiSeVen();
  });
  plegables.forEach(function (plegable) {
    plegable.addEventListener("toggle", decirSiSeVen);
  });

  // ── Al abrir, y al pasar del celular al escritorio ──

  anchoDeCelular.addEventListener("change", function () {
    if (!anchoDeCelular.matches) {
      cerrar();
      alSeleccionar(false);
    }
    rejilla.resumir();
  });

  decirSiSeVen();
  filas.forEach(enLaLista);
  formulario.setAttribute("data-con-panel", "");
  rejilla.resumir();
})();
