# -*- coding: utf-8 -*-
"""Pruebas de las búsquedas recientes CON FILTROS y de «Abrir en revisión de
diseños grandes» (16/12/2026).

    python pruebas_recientes.py

Lo que vigila:
  - una reciente guarda TODOS los filtros con los que se lanzó (tipos, años,
    origen, carpetas, clientes, proyectos, propiedades, fabricación, placa CE,
    modo de búsqueda) y al pulsarla los repone y da lo mismo que la primera vez;
  - los clientes/proyectos que aún no están en la lista (la cascada los trae
    después) se marcan igualmente al llegar;
  - las recientes antiguas (solo texto) siguen funcionando como antes;
  - «Abrir en revisión de diseños grandes» pide a SolidWorks ViewOnly=True
    (= revisión de diseños grandes) solo para ensamblajes, y explica en
    español por qué no se abre cuando falla.

Contra el servidor real, SOLO LECTURA. NUNCA toca SolidWorks: el objeto de
SolidWorks es uno falso. Y NUNCA escribe en las recientes de este equipo:
las QSettings de la ventana se cambian por un .ini temporal (y se comprueba
al final que las del registro no se han movido).
"""
import json
import os
import runpy
import sys
import tempfile
import time
import traceback

RAIZ = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["ALSI_SIN_DIALOGOS"] = "1"
os.environ["ALSI_SIN_CANDADO"] = "1"
os.environ["ALSI_SIN_PREFERENCIAS"] = "1"
sys.path.insert(0, RAIZ)
os.chdir(RAIZ)

INFORME = os.path.join(RAIZ, "pruebas_recientes_resultado.txt")
RESULTADOS = []


class _Tee:
    def __init__(self, ruta):
        self.f = open(ruta, "w", encoding="utf-8")

    def write(self, t):
        try:
            sys.__stdout__.write(t)
        except Exception:
            pass
        self.f.write(t)
        self.f.flush()

    def flush(self):
        self.f.flush()


TEE = _Tee(INFORME)
sys.stdout = TEE


def comprobar(texto, condicion, detalle=""):
    ok = bool(condicion)
    RESULTADOS.append((texto, ok, detalle))
    print("  %-62s %s%s" % (texto, "OK" if ok else "FALLO",
                            ("  · " + detalle) if detalle else ""))
    return ok


def titulo(t):
    print()
    print("-- %s %s" % (t, "-" * max(0, 64 - len(t))))


def esperar(cond, seg):
    from PyQt5.QtWidgets import QApplication
    t0 = time.time()
    while not cond() and time.time() - t0 < seg:
        QApplication.processEvents()
        time.sleep(0.02)
    return cond()


def busqueda_terminada(win, gen):
    st = getattr(win, '_fill', None)
    return (gen not in getattr(win, '_busquedas_ctx', {})
            and st is not None and st.get('gen') == gen and st['i'] >= len(st['res']))


def buscar(win, termino):
    """Búsqueda «a mano» (no automática) y espera a que acabe."""
    win.input_buscar.setText(termino)
    win.ejecutar_busqueda()
    gen = win._gen_busqueda
    esperar(lambda: busqueda_terminada(win, gen), 60)
    return gen


def filas_resultado(win):
    return list(win._fill['res']) if getattr(win, '_fill', None) else []


def cascada_quieta(win, seg=30):
    return esperar(lambda: not getattr(win, '_filtros_workers', [])
                   and not getattr(win, '_props_workers', []), seg)


def marcar_solo(win, lw, valores):
    win._marcar_lista(lw, valores)


# ---------------------------------------------------------------------------
class SpecFalso:
    def __init__(self, ruta):
        self.ruta = ruta
        self.DocumentType = 0
        self.ViewOnly = False
        self.ReadOnly = True
        self.Error = 0


class DocFalso:
    def __init__(self, en_revision=True):
        self.en_revision = en_revision

    def IsOpenedViewOnly(self):
        return self.en_revision


class DocComoCOM:
    """Como lo da SolidWorks de verdad por COM dinámico (medido el 16/12/2026):
    los métodos sin argumentos llegan como PROPIEDADES ya evaluadas."""
    def __init__(self, en_revision=True):
        self.IsOpenedViewOnly = en_revision


class SwFalso:
    """Lo mínimo de SldWorks.Application que usa la app."""
    def __init__(self, doc=True, error=0, en_revision=True, como_com=False):
        self.Visible = False
        self._como_com = como_com
        self.specs = []
        self.abiertos = []
        self._doc, self._error, self._en_rev = doc, error, en_revision

    def GetOpenDocSpec(self, ruta):
        s = SpecFalso(ruta)
        self.specs.append(s)
        return s

    def OpenDoc7(self, spec):
        self.abiertos.append((spec.ruta, spec.ViewOnly, spec.DocumentType))
        if not self._doc:
            spec.Error = self._error
            return None
        return (DocComoCOM if self._como_com else DocFalso)(self._en_rev)


def probar_revision_funcion(mod):
    titulo("1. REVISIÓN DE DISEÑOS GRANDES: LO QUE SE LE PIDE A SOLIDWORKS")
    f = mod.abrir_en_revision_grandes
    ruta = r"\\NAS\PROYECTOS\26098.E056 Conjunto cortina tobogán.SLDASM"
    sw = SwFalso()
    ok, msg = f(ruta, lambda: sw)
    comprobar("un ensamblaje se abre", ok and msg == "", msg)
    comprobar("se le pide a SolidWorks la revisión de diseños grandes (ViewOnly)",
              sw.abiertos == [(ruta, True, 2)], str(sw.abiertos))
    comprobar("y se hace visible SolidWorks", sw.Visible is True)
    comprobar("no se abre en solo lectura forzada (se puede seguir trabajando)",
              sw.specs and sw.specs[0].ReadOnly is False)

    llamado = []
    ok, msg = f(r"\\NAS\x\pieza.SLDPRT", lambda: llamado.append(1) or SwFalso())
    comprobar("una pieza no se intenta: es solo para ensamblajes",
              not ok and not llamado and "ensamblajes" in msg, msg)

    ok, msg = f(ruta, lambda: SwFalso(doc=False, error=524288))
    comprobar("sin datos de visualización: lo explica", not ok and "visualización" in msg, msg)
    ok, msg = f(ruta, lambda: SwFalso(doc=False, error=2))
    comprobar("archivo que no está: lo explica", not ok and "no encuentra" in msg, msg)
    ok, msg = f(ruta, lambda: SwFalso(doc=False, error=0))
    comprobar("fallo sin código: lo dice con el código", not ok and "código 0" in msg, msg)

    def no_hay_sw():
        raise RuntimeError("clase no registrada")
    ok, msg = f(ruta, no_hay_sw)
    comprobar("sin SolidWorks: avisa, no revienta",
              not ok and "conectar con SolidWorks" in msg, msg)

    ok, msg = f(ruta, lambda: SwFalso(en_revision=False))
    comprobar("si ya estaba abierto normal, lo dice", ok and "Ya estaba abierto" in msg, msg)
    ok, msg = f(ruta, lambda: SwFalso(en_revision=False, como_com=True))
    comprobar("también como lo da SolidWorks por COM (propiedad, no método)",
              ok and "Ya estaba abierto" in msg, msg)
    ok, msg = f(ruta, lambda: SwFalso(en_revision=True, como_com=True))
    comprobar("y abierto en revisión por COM: sin aviso", ok and msg == "", msg)


def probar_revision_hilo_y_menus(win, mod):
    from PyQt5.QtWidgets import QMenu
    titulo("2. REVISIÓN: EN SEGUNDO PLANO Y EN LOS MENÚS")
    sw = SwFalso()
    w = mod.AbrirRevisionWorker(r"\\NAS\a.SLDASM", None, conectar=lambda: sw)
    recibido = []
    w.hecho.connect(lambda r, ok, m: recibido.append((r, ok, m)))
    w.start()
    esperar(lambda: recibido, 10)
    w.wait(2000)
    comprobar("el hilo abre y avisa al terminar", recibido == [(r"\\NAS\a.SLDASM", True, "")],
              str(recibido))

    # Ni el menú ni la ventana pueden llegar al SolidWorks de verdad
    original = mod.AbrirRevisionWorker
    pedidos = []

    class WorkerFalso(original):
        def __init__(self, ruta, parent=None, conectar=None):
            pedidos.append(ruta)
            super().__init__(ruta, parent, conectar=lambda: SwFalso())
    mod.AbrirRevisionWorker = WorkerFalso

    vistos = []
    orig_exec = QMenu.exec_

    def menu_capturado(self, *a, **k):
        vistos.append([x.text() for x in self.actions()])
        return None
    QMenu.exec_ = menu_capturado
    try:
        buscar(win, "CURVA; A600")
        filas = filas_resultado(win)
        fila_asm = next((i for i, d in enumerate(filas) if str(d[0]).lower().endswith('.sldasm')), None)
        comprobar("hay un ensamblaje en la rejilla para probar el menú", fila_asm is not None)
        if fila_asm is not None:
            fila_tabla = next(r for r in range(win.tabla.rowCount())
                              if win.tabla.item(r, 0).text() == filas[fila_asm][10])
            win.tabla.setCurrentCell(fila_tabla, 5)
            win.mostrar_menu_contextual(win.tabla.visualItemRect(win.tabla.item(fila_tabla, 5)).center())
            comprobar("rejilla: el menú de un ensamblaje lo ofrece",
                      vistos and "Abrir en revisión de diseños grandes" in vistos[-1])
            win._menu_archivos(win.tabla, [filas[fila_asm][10]], win.mapToGlobal(win.rect().center()))
            comprobar("diálogos y explorador: también", "Abrir en revisión de diseños grandes" in vistos[-1])
            win._menu_archivos(win.tabla, [filas[fila_asm][10]] * 2, win.mapToGlobal(win.rect().center()))
            comprobar("con varios seleccionados no (se abre de uno en uno)",
                      "Abrir en revisión de diseños grandes" not in vistos[-1])
            win.abrir_revision_grandes(filas[fila_asm][10])
            comprobar("la acción lanza la apertura de ESE conjunto",
                      pedidos and os.path.basename(pedidos[-1]) == os.path.basename(filas[fila_asm][10]))
            esperar(lambda: not getattr(win, '_workers_revision', []), 10)
            comprobar("y el hilo se recoge al terminar", not getattr(win, '_workers_revision', []))
        win._menu_archivos(win.tabla, [r"\\NAS\x\pieza.SLDPRT"], win.mapToGlobal(win.rect().center()))
        comprobar("en una pieza no aparece (en SolidWorks 2019 es solo de conjuntos)",
                  "Abrir en revisión de diseños grandes" not in vistos[-1])
    finally:
        QMenu.exec_ = orig_exec
        mod.AbrirRevisionWorker = original


def probar_recientes(win, mod):
    titulo("3. LAS RECIENTES GUARDAN SUS FILTROS")
    win.qsettings.setValue("busquedas_recientes", json.dumps(["viejo sin filtros"]))
    win._refrescar_recientes()
    rec = win._leer_recientes()
    comprobar("una reciente antigua (solo texto) se sigue leyendo",
              rec == [{'termino': 'viejo sin filtros', 'filtros': None}], str(rec))
    aplicada = []
    orig_aplicar = win._aplicar_busqueda
    win._aplicar_busqueda = lambda t: aplicada.append(t)
    win._aplicar_reciente(rec[0])
    win._aplicar_busqueda = orig_aplicar
    comprobar("y al pulsarla busca el texto, como antes", aplicada == ['viejo sin filtros'])

    # -- Una búsqueda con filtros de verdad: ensamblajes, unos años, un cliente
    win._limpiar_filtros()
    cascada_quieta(win)
    for t, a in win.tipos_actions.items():
        a.setChecked(t == 'ENSAMBLAJES')
    años = [a for a in win._claves_lista(win.list_años) if str(a) in ('2018', '2020')]
    marcar_solo(win, win.list_años, años)
    win.refrescar_filtros_jerarquicos()
    cascada_quieta(win)
    clientes = win._claves_lista(win.list_clientes)
    cliente = 'VICASOL-1' if 'VICASOL-1' in clientes else (clientes[0] if clientes else None)
    comprobar("hay un cliente de muestra en la lista", cliente, str(cliente))
    marcar_solo(win, win.list_clientes, [cliente])
    win.refrescar_filtros_jerarquicos()
    cascada_quieta(win)
    mats = win._claves_lista(win.list_materiales)
    win.chk_laser.blockSignals(True)
    win.chk_laser.setChecked(False)
    win.chk_laser.blockSignals(False)
    buscar(win, "CURVA; A600")
    filas1 = sorted(d[10] for d in filas_resultado(win))
    comprobar("la búsqueda con filtros da resultados", filas1, "%d" % len(filas1))
    comprobar("y respeta los filtros (solo ensamblajes de ese cliente)",
              filas1 and all(str(d[0]).lower().endswith('.sldasm') and d[3] == cliente
                             for d in filas_resultado(win)))
    rec = win._leer_recientes()
    f = rec[0]['filtros'] if rec else None
    comprobar("queda la primera en recientes", rec and rec[0]['termino'] == "CURVA; A600")
    comprobar("con sus tipos", f and f['tipos'] == ['ENSAMBLAJES'], str(f and f['tipos']))
    comprobar("con sus años", f and sorted(map(str, f['años'])) == sorted(map(str, años)),
              str(f and f['años']))
    comprobar("con su cliente", f and f['clientes'] == [cliente], str(f and f['clientes']))
    comprobar("y el modo y el resto de filtros", f and f['modo'] == 'nombre'
              and f['checks'] == [] and f['placa_ce'] is False)
    comprobar("la vieja sigue detrás", len(rec) == 2 and rec[1]['termino'] == 'viejo sin filtros')

    # El chip lo cuenta
    chips = [win.recientes_lay.itemAt(i).widget() for i in range(win.recientes_lay.count())]
    tip = chips[0].toolTip() if chips else ""
    comprobar("el chip dice qué filtros lleva",
              "Tipos: ENSAMBLAJES" in tip and f"Clientes: {cliente}" in tip and "Años:" in tip,
              tip.replace("\n", " | ")[:140])
    comprobar("y el de la antigua no inventa filtros", len(chips) == 2 and "Tipos" not in chips[1].toolTip())

    # -- Otra búsqueda con los filtros limpios
    win._limpiar_filtros()
    cascada_quieta(win)
    buscar(win, "TUERCA M16")
    rec = win._leer_recientes()
    comprobar("la nueva pasa delante", [r['termino'] for r in rec][:2] == ["TUERCA M16", "CURVA; A600"])
    comprobar("y lleva sus filtros (todos los tipos)",
              set(rec[0]['filtros']['tipos']) == set(win.tipos_actions))

    # -- Volver a la primera: se reponen los filtros y da lo mismo.
    # Se vacía la lista de clientes para obligar a que el cliente llegue por
    # la cascada (el caso de verdad: con otros años, no estaría en la lista).
    win.list_clientes.clear()
    g0 = win._gen_busqueda
    win._aplicar_reciente(rec[1])
    esperar(lambda: win._gen_busqueda > g0 and busqueda_terminada(win, win._gen_busqueda), 60)
    cascada_quieta(win)
    comprobar("al pulsarla se relanza la búsqueda", win._gen_busqueda > g0)
    comprobar("el texto vuelve", win.input_buscar.text() == "CURVA; A600")
    comprobar("los tipos vuelven", win.get_selected_tipos() == ['ENSAMBLAJES'],
              str(win.get_selected_tipos()))
    comprobar("los años vuelven",
              sorted(map(str, win.get_selected_items(win.list_años))) == sorted(map(str, años)))
    comprobar("y sus chips", all(c.isChecked() == (t in map(str, años))
                                 for t, c in win.chips_años.items()))
    comprobar("el cliente vuelve aunque no estuviera en la lista",
              win.get_selected_items(win.list_clientes) == [cliente],
              str(win.get_selected_items(win.list_clientes)))
    filas2 = sorted(d[10] for d in filas_resultado(win))
    comprobar("y da exactamente los mismos resultados", filas2 == filas1,
              "%d frente a %d" % (len(filas2), len(filas1)))
    comprobar("no se queda nada pendiente", not getattr(win, '_marcas_pendientes', None))
    comprobar("reponerla no la duplica",
              [r['termino'] for r in win._leer_recientes()].count("CURVA; A600") == 1)

    titulo("4. MÁS CASOS")
    # Propiedades, fabricación, placa CE, proyecto y modo «conjuntos»
    proyectos = [t.split(' - ')[0] for t in win._claves_lista(win.list_proyectos)][:1]
    foto = win._capturar_filtros()
    foto.update({'materiales': mats[:1], 'checks': ['chk_laser', 'chk_onda'],
                 'placa_ce': True, 'modo': 'contiene', 'proyectos': proyectos})
    g0 = win._gen_busqueda
    win._aplicar_reciente({'termino': 'AC30-Q6A014', 'filtros': foto})
    esperar(lambda: win._gen_busqueda > g0 and busqueda_terminada(win, win._gen_busqueda), 60)
    cascada_quieta(win)
    comprobar("material repuesto", win.get_selected_items(win.list_materiales) == mats[:1])
    comprobar("fabricación repuesta", win.chk_laser.isChecked() and win.chk_onda.isChecked()
              and not win.chk_torno.isChecked())
    comprobar("placa CE repuesta", win.btn_placa_ce.isChecked())
    comprobar("proyecto repuesto",
              [t.split(' - ')[0] for t in win.get_selected_items(win.list_proyectos)] == proyectos,
              str(proyectos))
    comprobar("modo «conjuntos que lo llevan» repuesto", win.modo_busqueda == 'contiene')
    comprobar("y la búsqueda sale con todo eso", win._fill['ctx'].get('filtros', {}).get('placa_ce') is True)
    # Y de vuelta al modo normal sin lanzar dos búsquedas
    g0 = win._gen_busqueda
    win._aplicar_reciente({'termino': 'TUERCA M16', 'filtros': win._leer_recientes()[0]['filtros']})
    esperar(lambda: win._gen_busqueda > g0 and busqueda_terminada(win, win._gen_busqueda), 60)
    cascada_quieta(win)
    comprobar("vuelve al modo normal", win.modo_busqueda == 'nombre')
    comprobar("con una sola búsqueda", win._gen_busqueda == g0 + 1, "%d" % (win._gen_busqueda - g0))
    comprobar("placa CE quitada", not win.btn_placa_ce.isChecked())

    # Tope y repetidos
    for t in ("uno", "dos", "tres", "dos"):
        win._push_reciente(t, win._capturar_filtros())
    comprobar("se guardan 3 y sin repetir",
              [r['termino'] for r in win._leer_recientes()] == ["dos", "tres", "uno"])
    # Una búsqueda automática (la de un filtro) no entra en recientes
    antes = win._leer_recientes()
    win.input_buscar.setText("zzzz automatica")
    win.ejecutar_busqueda(auto=True)
    g = win._gen_busqueda
    esperar(lambda: busqueda_terminada(win, g), 60)
    comprobar("las búsquedas automáticas no entran", win._leer_recientes() == antes)
    # Basura en el registro no rompe nada
    win.qsettings.setValue("busquedas_recientes", "{esto no es json")
    comprobar("si lo guardado está roto, no revienta", win._leer_recientes() == [])
    win._refrescar_recientes()


def resumen():
    print()
    print("=" * 76)
    fallos = [r for r in RESULTADOS if not r[1]]
    print("  %d pruebas · %d OK · %d FALLO" % (len(RESULTADOS), len(RESULTADOS) - len(fallos),
                                            len(fallos)))
    for t, _ok, d in fallos:
        print("   FALLO %s %s" % (t, d))
    print("=" * 76)
    return 1 if fallos else 0


def main():
    from PyQt5.QtCore import QSettings
    from PyQt5.QtWidgets import QApplication
    salida = {}
    real = QSettings("ALSI", "BuscadorPiezas")
    recientes_reales = real.value("busquedas_recientes", None)
    profunda_real = real.value("busqueda_profunda", None)
    ini = os.path.join(tempfile.mkdtemp(prefix="alsi_pruebas_rec_"), "prefs.ini")

    def _exec(self):
        sys.stdout = TEE
        try:
            win = next(x for x in QApplication.topLevelWidgets()
                       if type(x).__name__ == "BuscadorPiezas")
            mod = sys.modules["__main__"]
            # Nada de escribir en las recientes de este equipo
            win.qsettings = QSettings(ini, QSettings.IniFormat)
            print("PRUEBAS DE RECIENTES CON FILTROS Y REVISIÓN DE DISEÑOS GRANDES")
            probar_revision_funcion(mod)
            win._carga_inicial_diferida()
            esperar(lambda: win.db.esta_disponible(), 30)
            cascada_quieta(win)
            probar_revision_hilo_y_menus(win, mod)
            probar_recientes(win, mod)
            win._detener_workers_de_fondo()
            titulo("5. NO SE HA TOCADO NADA DE ESTE EQUIPO")
            real.sync()
            comprobar("las recientes del registro siguen igual",
                      real.value("busquedas_recientes", None) == recientes_reales)
            comprobar("y la preferencia de subconjuntos también",
                      real.value("busqueda_profunda", None) == profunda_real)
        except Exception:
            print("EXCEPCION:")
            traceback.print_exc()
            RESULTADOS.append(("la batería termina sin excepciones", False, ""))
        salida["codigo"] = resumen()
        import arnes_pruebas
        arnes_pruebas.salir(salida["codigo"], TEE)
        return 0

    QApplication.exec_ = _exec
    sys.argv = ["buscar_piezas.py"]
    try:
        runpy.run_path(os.path.join(RAIZ, "buscar_piezas.py"), run_name="__main__")
    except SystemExit:
        pass
    return salida.get("codigo", 1)


if __name__ == "__main__":
    import arnes_pruebas
    arnes_pruebas.salir(main(), TEE)
