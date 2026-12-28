// La rejilla de captura de la hoja de avance en el escritorio (#26 de la spec #20; ADR 0031): la
// tabla que pinta el servidor (avance/templates/avance/hoja.html y _fila.html) se captura con el
// teclado, sin recargar la página.
//
// - «Capturar en: Cantidad | %» elige qué se escribe en «Hoy» de las partidas con medida; las que
//   no tienen medida van siempre en %. Lo ya escrito se queda como se escribió: cambiar de modo no
//   cambia lo que se va a registrar.
// - Al escribir, el renglón dice su «Nuevo %» y su «Δ» contra lo que llevaba, con la regla del
//   servidor (avanceEscrito, de static/js/avance-en-vivo.js: aritmética entera, no punto
//   flotante). Si el % no cambia, lo dice y no cuenta; si la cantidad pasa del total y el % sube,
//   lo marca «más de lo presupuestado».
// - Enter o ↓ pasan al campo del siguiente renglón capturable (↑, al anterior), sin mandar el
//   formulario, y nunca lo dejan bajo el panel de envío.
// - Casillas por renglón y por grupo (solo de las capturables) y la acción en bloque: «Completas»
//   (la cantidad igual al total con medida, 100 % sin ella) y «a … %». Las dos solo suben: antes de
//   aplicar avisan cuántas de las marcadas quedarían igual o bajarían, y esas no se tocan.
// - El panel «Registrar avance (N)» cuenta en vivo lo que cambia y cuántas bajan. El motivo y las
//   fotos van plegados y se abren cuando faltan; el maistro se pide si cambia algo propio.
// - Al mandar viajan solo los renglones que cambian, cada uno con el % que tenía al abrir la hoja
//   (tenia-<pk>): el servidor rechaza solo el que otra persona capturó mientras tanto.
//
// En el celular (por debajo de 64rem), la misma rejilla es la lista con su panel inferior
// (static/js/hoja-de-avance-en-el-celular.js, que la página carga después): ese script la captura
// con lo que este le da en window.rejillaDeAvance, y mientras está encendido (data-con-panel en el
// formulario) el panel de envío habla como el celular («Registrar avance» sin número, «Sin cambios
// todavía») y la acción en bloque se aplica sin preguntar a las que suben y dice cuántas se quedan
// como iban.
//
//   rejillaDeAvance.filas                 -> los renglones capturables, en el orden de la hoja:
//                                            {tr, pk, tenia, total, vista, unidad, nombre, grupo,
//                                             en, campos, marca, estado: {vacio | invalido |
//                                             porcentaje, excede, cambia, baja}}
//   rejillaDeAvance.poner(fila, en, texto) -> escribe en su «Hoy» (cantidad o %) y vuelve a contar
//   rejillaDeAvance.oir(funcion)          -> funcion(fila) cada vez que un renglón se vuelve a leer
//   rejillaDeAvance.resumir()             -> el panel de envío, otra vez
//   rejillaDeAvance.contarMarcadas()      -> tras marcar o desmarcar casillas
//   rejillaDeAvance.maximoDeFotos
//   rejillaDeAvance.plural(n, una, varias), .crear(etiqueta, atributos, texto)
//                                         -> las ayudas de los dos scripts
//   rejillaDeAvance.sigueIgual(tenia)     -> «sigue en 75 %: no hay cambio que registrar»
//   rejillaDeAvance.deMas(cuanto)         -> la etiqueta «más de lo presupuestado (cuanto)»
//
// La página la carga solo a quien captura (con «Capturar avance», en un lote vigente y sin el saldo
// inicial abierto), después de cantidad-escrita.js y avance-en-vivo.js. Archivo estático y sin nada
// en línea: lo exige la CSP (config/settings.py).
(function () {
  "use strict";

  var formulario = document.querySelector("[data-rejilla-de-avance]");
  var barra = formulario && formulario.querySelector("[data-barra-de-captura]");
  var panel = formulario && formulario.querySelector("[data-envio]");
  if (!barra || !panel || !window.avanceEscrito) {
    return;
  }
  var CANTIDAD = "cantidad";
  var PORCENTAJE = "porcentaje";
  var MENOS = "−";
  var maximoDeFotos = parseInt(formulario.dataset.maximo, 10) || 5;
  var anchoDeCelular = window.matchMedia("(max-width: 63.99rem)");
  var oyentes = [];

  // ¿Se captura con la lista del celular? Con su panel encendido y por debajo de 64rem.
  function celular() {
    return anchoDeCelular.matches && formulario.hasAttribute("data-con-panel");
  }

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

  // Lo que dice un renglón cuyo valor deja el % que ya tenía.
  function sigueIgual(tenia) {
    return "sigue en " + tenia + " %: no hay cambio que registrar";
  }

  // La etiqueta de la cantidad que pasa del total; con `cuanto`, lo escrito entre paréntesis.
  function deMas(cuanto) {
    var texto = "más de lo presupuestado" + (cuanto ? " (" + cuanto + ")" : "");
    return crear("span", { class: "etiqueta etiqueta--de-mas", "data-de-mas": "" }, texto);
  }

  function casilla(etiqueta, marca) {
    var caja = crear("label", { class: "rejilla__marca" });
    var entrada = crear("input", { type: "checkbox", "aria-label": etiqueta });
    entrada.setAttribute(marca, "");
    caja.appendChild(entrada);
    return { caja: caja, entrada: entrada };
  }

  // ── Los renglones capturables ──

  function campoNuevo(fila, en) {
    var caja = crear("span", { class: "rejilla__hoy", "data-en": en });
    var campo = crear("input", {
      type: "text",
      name: en + "-" + fila.pk,
      inputmode: en === CANTIDAD ? "decimal" : "numeric",
      size: "8",
      autocomplete: "off",
      "aria-label":
        "Hoy, " + (en === CANTIDAD ? "cantidad acumulada hecha" : "en %") + ": " + fila.nombre,
    });
    caja.appendChild(campo);
    caja.appendChild(document.createTextNode(" "));
    caja.appendChild(
      crear(
        "span",
        { class: "tenue" },
        en === CANTIDAD ? "de " + fila.vista + " " + fila.unidad : "%"
      )
    );
    return caja;
  }

  var filas = [];
  formulario.querySelectorAll("tr[data-renglon]").forEach(function (tr) {
    var celda = tr.querySelector("td[data-hoy]");
    var servido = celda && celda.querySelector("input[type=text]");
    var tenia = celda && celda.querySelector("input[name^='tenia-']");
    if (!servido || !tenia) {
      return; // en solo lectura: pendiente, retirada o de otro lote
    }
    var nombre = tr.querySelector("[data-nombre]");
    var fila = {
      tr: tr,
      pk: tr.dataset.renglon,
      tenia: parseInt(tenia.value, 10),
      teniaCampo: tenia,
      total: celda.dataset.medidaTotal || null,
      vista: celda.dataset.medidaVista || "",
      unidad: celda.dataset.medidaUnidad || "",
      conMaistro: celda.hasAttribute("data-con-maistro"),
      nombre: nombre ? nombre.getAttribute("title") || nombre.textContent.trim() : "",
      grupo: tr.closest("tbody"),
      nuevo: tr.querySelector("[data-nuevo]"),
      delta: tr.querySelector("[data-delta]"),
      campos: {},
      cajas: {},
      estado: { vacio: true },
    };
    var en = servido.name.indexOf(CANTIDAD + "-") === 0 ? CANTIDAD : PORCENTAJE;
    var caja = crear("span", { class: "rejilla__hoy", "data-en": en });
    celda.insertBefore(caja, servido);
    caja.appendChild(servido);
    var sufijo = caja.nextSibling;
    while (sufijo && sufijo.nodeType === 3) {
      var hueco = sufijo;
      sufijo = sufijo.nextSibling;
      caja.appendChild(hueco);
    }
    if (sufijo && sufijo.matches && sufijo.matches("span.tenue")) {
      caja.appendChild(sufijo);
    }
    fila.campos[en] = servido;
    fila.cajas[en] = caja;
    if (fila.total) {
      var otro = en === CANTIDAD ? PORCENTAJE : CANTIDAD;
      fila.cajas[otro] = campoNuevo(fila, otro);
      fila.campos[otro] = fila.cajas[otro].querySelector("input");
      celda.appendChild(fila.cajas[otro]);
    }
    fila.en = en;
    fila.aviso = crear("span", { class: "rejilla__aviso", "data-aviso-renglon": "" });
    fila.aviso.hidden = true;
    celda.appendChild(fila.aviso);
    var marca = casilla("Marcar «" + fila.nombre + "»", "data-marca");
    fila.marca = marca.entrada;
    tr.querySelector("th").insertBefore(marca.caja, tr.querySelector("th").firstChild);
    mostrar(fila, en);
    filas.push(fila);
  });
  if (!filas.length) {
    return;
  }

  // Qué campo de «Hoy» se ve: el de la cantidad o el del %.
  function mostrar(fila, en) {
    fila.en = en;
    Object.keys(fila.cajas).forEach(function (cual) {
      fila.cajas[cual].hidden = cual !== en;
    });
  }

  function escribir(fila, en, texto) {
    mostrar(fila, en);
    Object.keys(fila.campos).forEach(function (cual) {
      fila.campos[cual].value = cual === en ? texto : "";
    });
  }

  // ── Leer y pintar un renglón ──

  function leer(fila) {
    var texto = fila.campos[fila.en].value.trim();
    if (!texto) {
      return { vacio: true };
    }
    var porcentaje;
    var excede = false;
    if (fila.en === CANTIDAD) {
      var leida = window.avanceEscrito.cantidad(texto, fila.total);
      if (!leida) {
        return {
          invalido: "La cantidad no es válida: escríbela como 18 o 1,234.5, con hasta 6 decimales.",
        };
      }
      porcentaje = leida.porcentaje;
      excede = leida.excede;
    } else {
      porcentaje = window.avanceEscrito.porcentaje(texto);
      if (porcentaje === null) {
        return { invalido: "El % no es válido: escribe un entero de 0 a 100." };
      }
    }
    return {
      porcentaje: porcentaje,
      excede: excede,
      cambia: porcentaje !== fila.tenia,
      baja: porcentaje < fila.tenia,
    };
  }

  function pintar(fila) {
    var estado = (fila.estado = leer(fila));
    var cambia = !!estado.cambia;
    fila.tr.classList.toggle("renglon--sube", cambia && !estado.baja);
    fila.tr.classList.toggle("renglon--baja", cambia && estado.baja);
    fila.tr.classList.toggle("renglon--invalido", !!estado.invalido);
    fila.campos[fila.en].setAttribute("aria-invalid", estado.invalido ? "true" : "false");
    fila.nuevo.textContent = cambia ? estado.porcentaje + " %" : "";
    var diferencia = cambia ? estado.porcentaje - fila.tenia : 0;
    fila.delta.textContent = cambia ? (diferencia > 0 ? "+" : MENOS) + Math.abs(diferencia) : "";
    fila.aviso.textContent = "";
    if (estado.invalido) {
      fila.aviso.textContent = estado.invalido;
    } else if (!estado.vacio && !cambia) {
      fila.aviso.textContent = sigueIgual(fila.tenia);
    } else if (cambia && estado.excede) {
      fila.aviso.appendChild(deMas());
    }
    fila.aviso.hidden = !fila.aviso.firstChild;
    oyentes.forEach(function (oyente) {
      oyente(fila);
    });
  }

  // ── El panel ──

  var resumen = panel.querySelector("[data-resumen]");
  var registrar = panel.querySelector("[data-registrar]");
  var errorDelEnvio = panel.querySelector("[data-error-envio]");
  var plegables = {
    motivo: panel.querySelector("[data-plegable=motivo]"),
    fotos: panel.querySelector("[data-plegable=fotos]"),
  };
  var motivo = panel.querySelector("[name=motivo]");
  var vistas = panel.querySelector("[data-vistas]");
  var entradaDeFotos = panel.querySelector("[data-fotos]");
  var maistro = formulario.querySelector("[name=maistro]");

  function cuenta() {
    var cambian = filas.filter(function (fila) {
      return fila.estado.cambia;
    });
    return {
      cambian: cambian,
      bajan: cambian.filter(function (fila) {
        return fila.estado.baja;
      }).length,
      invalidas: filas.filter(function (fila) {
        return fila.estado.invalido;
      }).length,
    };
  }

  function resumir() {
    var c = cuenta();
    var n = c.cambian.length;
    var enElCelular = celular();
    registrar.textContent = n || !enElCelular ? "Registrar avance (" + n + ")" : "Registrar avance";
    if (!n && !c.invalidas) {
      resumen.textContent = enElCelular
        ? "Sin cambios todavía"
        : "Sin cambios: escribe en «Hoy» lo que va hecho en total, no solo lo de hoy.";
      return;
    }
    var partes = [n + " " + plural(n, "cambia", "cambian")];
    if (c.bajan) {
      partes.push(c.bajan + " " + plural(c.bajan, "baja, pide motivo", "bajan, piden motivo"));
    }
    if (c.invalidas) {
      partes.push(
        c.invalidas + " " + plural(c.invalidas, "no es válida", "no son válidas")
      );
    }
    resumen.textContent = partes.join(" · ");
  }

  function todo() {
    filas.forEach(pintar);
    resumir();
  }

  // El campo que toma el foco no queda bajo la cabecera ni bajo el panel pegado al pie.
  function aLaVista(campo) {
    var caja = campo.closest("td").getBoundingClientRect();
    var arriba = parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0;
    var abajo = window.innerHeight - 8;
    if (getComputedStyle(panel).position === "sticky") {
      abajo = Math.min(abajo, panel.getBoundingClientRect().top - 8);
    }
    if (caja.bottom > abajo) {
      window.scrollBy({ top: caja.bottom - abajo, left: 0, behavior: "instant" });
    } else if (caja.top < arriba) {
      window.scrollBy({ top: caja.top - arriba, left: 0, behavior: "instant" });
    }
  }

  // Con el panel pegado al pie, lo que toma el foco con Tab o un clic se acomoda sobre él (y sobre
  // la navegación de abajo del celular, que es lo que lo separa del pie).
  function margenDeFoco() {
    var estilo = getComputedStyle(panel);
    var pegado = estilo.position === "sticky";
    document.documentElement.style.scrollPaddingBottom = pegado
      ? panel.offsetHeight + (parseFloat(estilo.bottom) || 0) + 8 + "px"
      : "";
  }
  if (window.ResizeObserver) {
    new ResizeObserver(margenDeFoco).observe(panel);
  }
  window.addEventListener("resize", margenDeFoco);

  function filaDe(elemento) {
    var tr = elemento.closest("tr[data-renglon]");
    return filas.find(function (fila) {
      return fila.tr === tr;
    });
  }

  function enfocar(fila) {
    var campo = fila.campos[fila.en];
    campo.focus({ preventScroll: true });
    campo.select();
    aLaVista(campo);
  }

  // ── Escribir en «Hoy» ──

  formulario.addEventListener("input", function (evento) {
    var objetivo = evento.target;
    if (objetivo === motivo) {
      errorDelEnvio.hidden = true;
      return;
    }
    var fila = objetivo.closest("td[data-hoy]") && filaDe(objetivo);
    if (!fila) {
      return;
    }
    var en = objetivo.closest("[data-en]").dataset.en;
    fila.en = en;
    Object.keys(fila.campos).forEach(function (cual) {
      if (cual !== en) {
        fila.campos[cual].value = "";
      }
    });
    pintar(fila);
    resumir();
  });

  formulario.addEventListener("focusin", function (evento) {
    if (evento.target.closest("td[data-hoy]")) {
      aLaVista(evento.target);
    }
  });

  formulario.addEventListener("keydown", function (evento) {
    var objetivo = evento.target;
    if (evento.key === "Enter" && objetivo.matches("[data-a-porcentaje]")) {
      evento.preventDefault();
      aPorcentaje.click();
      return;
    }
    var fila = objetivo.closest("td[data-hoy]") && filaDe(objetivo);
    if (!fila || ["Enter", "ArrowDown", "ArrowUp"].indexOf(evento.key) === -1) {
      return;
    }
    evento.preventDefault();
    var siguiente = filas[filas.indexOf(fila) + (evento.key === "ArrowUp" ? -1 : 1)];
    if (siguiente) {
      enfocar(siguiente);
    }
  });

  // ── «Capturar en: Cantidad | %» ──

  barra.querySelectorAll("[name=capturar-en]").forEach(function (opcion) {
    opcion.addEventListener("change", function () {
      filas.forEach(function (fila) {
        if (fila.total && !fila.campos[fila.en].value.trim()) {
          mostrar(fila, opcion.value);
        }
      });
    });
  });

  // ── Las casillas ──

  var marcadas = barra.querySelector("[data-marcadas]");
  var grupos = [];
  formulario.querySelectorAll("tbody[data-grupo]").forEach(function (tbody) {
    var suyas = filas.filter(function (fila) {
      return fila.grupo === tbody;
    });
    var banda = tbody.querySelector("[data-banda] th");
    if (!suyas.length || !banda) {
      return;
    }
    var marca = casilla("Marcar las de " + tbody.dataset.grupo, "data-marca-grupo");
    banda.insertBefore(marca.caja, banda.firstChild);
    marca.entrada.addEventListener("change", function () {
      suyas.forEach(function (fila) {
        fila.marca.checked = marca.entrada.checked;
      });
      contarMarcadas();
    });
    grupos.push({ entrada: marca.entrada, filas: suyas });
  });

  function lasMarcadas() {
    return filas.filter(function (fila) {
      return fila.marca.checked;
    });
  }

  function contarMarcadas() {
    var n = lasMarcadas().length;
    marcadas.textContent = n ? n + " " + plural(n, "marcada", "marcadas") : "Ninguna marcada";
    grupos.forEach(function (grupo) {
      var del = grupo.filas.filter(function (fila) {
        return fila.marca.checked;
      }).length;
      grupo.entrada.checked = del > 0 && del === grupo.filas.length;
      grupo.entrada.indeterminate = del > 0 && del < grupo.filas.length;
    });
    olvidarLaPregunta();
  }

  filas.forEach(function (fila) {
    fila.marca.addEventListener("change", contarMarcadas);
  });

  // ── La acción en bloque: solo sube ──

  var completas = barra.querySelector("[data-completas]");
  var aPorcentaje = barra.querySelector("[data-aplicar]");
  var campoDelPorcentaje = barra.querySelector("[data-a-porcentaje]");
  var avisoEnBloque = barra.querySelector("[data-aviso-en-bloque]");
  var pregunta = avisoEnBloque.querySelector("[data-pregunta]");
  var confirmar = avisoEnBloque.querySelector("[data-confirmar]");
  var cancelar = avisoEnBloque.querySelector("[data-cancelar]");
  var pendiente = null;

  function decir(texto, conConfirmacion) {
    pregunta.textContent = texto;
    confirmar.parentNode.hidden = !conConfirmacion;
    avisoEnBloque.hidden = !texto;
  }

  function olvidarLaPregunta() {
    pendiente = null;
    decir("", false);
  }

  // El % con que se compara cada marcada: lo escrito hoy si se lee; si no, lo que llevaba.
  function actual(fila) {
    return fila.estado.porcentaje === undefined ? fila.tenia : fila.estado.porcentaje;
  }

  function enBloque(objetivo, poner) {
    var marcas = lasMarcadas();
    if (!marcas.length) {
      decir("Marca al menos una partida.", false);
      return;
    }
    var suben = marcas.filter(function (fila) {
      return actual(fila) < objetivo;
    });
    var iguales = marcas.filter(function (fila) {
      return actual(fila) === objetivo;
    }).length;
    var bajarian = marcas.length - suben.length - iguales;
    function aplicar() {
      suben.forEach(poner);
      olvidarLaPregunta();
      todo();
    }
    if (!iguales && !bajarian) {
      aplicar();
      return;
    }
    if (celular()) {
      // En el celular se aplica sin preguntar a las que suben; las demás se quedan como iban.
      aplicar();
      var quedan = iguales + bajarian;
      var cuantas =
        quedan === marcas.length && quedan > 1
          ? "las " + quedan + " se quedan como iban"
          : quedan + " " + plural(quedan, "se queda como iba", "se quedan como iban");
      decir(
        "De " + plural(marcas.length, "la marcada", "las " + marcas.length + " marcadas") + ", " +
          cuantas + ": la acción en bloque solo sube.",
        false
      );
      return;
    }
    var partes = [];
    if (iguales) {
      partes.push(iguales + " " + plural(iguales, "quedaría igual", "quedarían igual"));
    }
    if (bajarian) {
      partes.push(bajarian + " " + plural(bajarian, "bajaría", "bajarían"));
    }
    var texto =
      "De " + plural(marcas.length, "la marcada", "las " + marcas.length + " marcadas") + ", " +
      partes.join(" y ") + ": " + plural(iguales + bajarian, "esa no se toca.", "esas no se tocan.");
    if (!suben.length) {
      decir(texto, false);
      return;
    }
    pendiente = aplicar;
    confirmar.textContent =
      suben.length === 1 ? "Aplicar a la que sube" : "Aplicar a las " + suben.length + " que suben";
    decir(texto, true);
  }

  completas.addEventListener("click", function () {
    enBloque(100, function (fila) {
      if (fila.total) {
        escribir(fila, CANTIDAD, fila.vista);
      } else {
        escribir(fila, PORCENTAJE, "100");
      }
    });
  });

  aPorcentaje.addEventListener("click", function () {
    var objetivo = window.avanceEscrito.porcentaje(campoDelPorcentaje.value.trim());
    if (objetivo === null) {
      campoDelPorcentaje.setAttribute("aria-invalid", "true");
      decir("Escribe el % al que van: un entero de 0 a 100.", false);
      return;
    }
    campoDelPorcentaje.removeAttribute("aria-invalid");
    enBloque(objetivo, function (fila) {
      escribir(fila, PORCENTAJE, String(objetivo));
    });
  });

  confirmar.addEventListener("click", function () {
    if (pendiente) {
      pendiente();
    }
  });
  cancelar.addEventListener("click", olvidarLaPregunta);

  // ── Mandar solo lo que cambia ──

  var apagados = [];

  function apagar(campo) {
    campo.disabled = true;
    apagados.push(campo);
  }

  function fotosListas() {
    return vistas ? vistas.querySelectorAll("input[name=foto]").length : 0;
  }

  function falla(texto, foco) {
    errorDelEnvio.textContent = texto;
    errorDelEnvio.hidden = false;
    pedido = [];
    if (foco) {
      foco.focus();
    }
  }

  // Lo que el último envío dijo que falta. Al quedar lista la primera foto
  // (static/js/fotos-de-avance.js) deja de pedirlas; lo demás se sigue diciendo.
  var pedido = [];
  var DE_FOTOS = "lo que sube pide de 1 a " + maximoDeFotos + " fotos";

  function loQueFalta(faltan) {
    var texto = faltan.join(" y ");
    return texto.charAt(0).toUpperCase() + texto.slice(1) + ".";
  }

  formulario.addEventListener("foto-lista", function () {
    if (pedido.indexOf(DE_FOTOS) === -1) {
      return;
    }
    pedido = pedido.filter(function (falta) {
      return falta !== DE_FOTOS;
    });
    if (pedido.length) {
      errorDelEnvio.textContent = loQueFalta(pedido);
    } else {
      errorDelEnvio.hidden = true;
    }
  });

  formulario.addEventListener("submit", function (evento) {
    todo();
    var c = cuenta();
    var fotos = fotosListas();
    var suben = c.cambian.length - c.bajan;
    var faltan = [];
    var foco = null;
    var enElCelular = celular();
    if (c.invalidas) {
      evento.preventDefault();
      var invalida = filas.find(function (fila) {
        return fila.estado.invalido;
      });
      if (enElCelular) {
        falla(
          c.invalidas + " " + plural(c.invalidas, "partida tiene", "partidas tienen") +
            " algo que no es un número válido: ábrela y corrígelo o bórralo.",
          null
        );
        return;
      }
      falla(
        c.invalidas + " " + plural(c.invalidas, "partida tiene", "partidas tienen") +
          " una cifra que no es válida: corrígela o bórrala.",
        invalida.campos[invalida.en]
      );
      return;
    }
    if (!c.cambian.length) {
      evento.preventDefault();
      falla(
        enElCelular
          ? "No has cambiado ninguna partida."
          : "No hay cambios que registrar: no se registró nada.",
        null
      );
      return;
    }
    var propias = c.cambian.some(function (fila) {
      return fila.conMaistro;
    });
    if (propias && maistro && !maistro.value) {
      evento.preventDefault();
      falla("Elige el maistro mayor que hizo el trabajo.", maistro);
      return;
    }
    if (c.bajan && !motivo.value.trim()) {
      faltan.push("lo que baja pide motivo");
      plegables.motivo.open = true;
      foco = motivo;
    }
    if (suben && !fotos) {
      faltan.push(DE_FOTOS);
      plegables.fotos.open = true;
      foco = foco || entradaDeFotos;
    }
    if (faltan.length) {
      evento.preventDefault();
      falla(loQueFalta(faltan), foco);
      pedido = faltan;
      return;
    }
    errorDelEnvio.hidden = true;
    filas.forEach(function (fila) {
      var viaja = fila.estado.cambia;
      Object.keys(fila.campos).forEach(function (cual) {
        if (!viaja || cual !== fila.en) {
          apagar(fila.campos[cual]);
        }
      });
      if (!viaja) {
        apagar(fila.teniaCampo);
      }
    });
    barra.querySelectorAll("[name=capturar-en]").forEach(apagar);
  });

  // Con «Atrás», la página vuelve como se dejó: los campos apagados al mandar vuelven a servir.
  window.addEventListener("pageshow", function () {
    apagados.forEach(function (campo) {
      campo.disabled = false;
    });
    apagados = [];
  });

  // ── Al abrir ──

  barra.hidden = false;
  if (!motivo.value.trim() && plegables.motivo) {
    plegables.motivo.open = false;
  }
  if (!fotosListas() && plegables.fotos) {
    plegables.fotos.open = false;
  }
  contarMarcadas();
  todo();
  margenDeFoco();

  window.rejillaDeAvance = {
    filas: filas,
    poner: function (fila, en, texto) {
      escribir(fila, en, texto);
      pintar(fila);
      resumir();
    },
    oir: function (oyente) {
      oyentes.push(oyente);
    },
    resumir: resumir,
    contarMarcadas: contarMarcadas,
    maximoDeFotos: maximoDeFotos,
    plural: plural,
    crear: crear,
    sigueIgual: sigueIgual,
    deMas: deMas,
  };
})();
