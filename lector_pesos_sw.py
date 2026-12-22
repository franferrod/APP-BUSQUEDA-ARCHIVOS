# -*- coding: utf-8 -*-
"""Calcula peso/volumen/area DE VERDAD abriendo una COPIA LOCAL de cada pieza en
un SolidWorks propio (proceso nuevo, oculto, prioridad baja). Nunca guarda, nunca
abre el archivo del NAS, nunca toca otro SolidWorks ni la BD.
   python lector_pesos_sw.py <lista.jsonl> <salida.jsonl> <log> [max_segundos]
"""
import sys, os, json, time, subprocess, threading, shutil, hashlib, tempfile
import pythoncom, win32com.client.dynamic, win32process, win32gui, win32con
EXE = r"C:\Program Files\SOLIDWORKS Corp\SOLIDWORKS\SLDWORKS.exe"
CADA, TOPE = 400, 90          # reinicio cada N piezas; segundos maximos por pieza
LISTA, SAL, LOG = sys.argv[1:4]; FIN = time.time() + float(sys.argv[4]) if len(sys.argv) > 4 else None
PARAR = SAL + ".parar"
lg = open(LOG, "a", encoding="utf-8")
def p(*a): lg.write(time.strftime("%d/%m %H:%M:%S ") + " ".join(map(str, a)) + "\n"); lg.flush()
val = lambda x: x() if callable(x) and not isinstance(x, win32com.client.dynamic.CDispatch) else x
def larga(r): return r if len(r) < 248 else ("\\\\?\\UNC\\" + r[2:] if r.startswith("\\\\") else "\\\\?\\" + r)

class SW:
    def __init__(s): s.proc = None; s.app = None; s.n = 0; s.limite = None
    def ocultar(s):
        def cb(h, _):
            if win32process.GetWindowThreadProcessId(h)[1] == s.proc.pid and win32gui.IsWindowVisible(h):
                win32gui.ShowWindow(h, win32con.SW_HIDE)
        try: win32gui.EnumWindows(cb, None)
        except Exception: pass
    def arrancar(s):
        si = subprocess.STARTUPINFO(); si.dwFlags = 1; si.wShowWindow = 0
        t = time.time(); s.proc = subprocess.Popen([EXE], startupinfo=si, creationflags=0x4000)
        s.app = None
        while time.time() - t < 240 and s.app is None:
            s.ocultar()
            rot = pythoncom.GetRunningObjectTable(); ctx = pythoncom.CreateBindCtx(0)
            for mk in rot:
                try:
                    if mk.GetDisplayName(ctx, None).endswith("SolidWorks_PID_%d" % s.proc.pid):
                        s.app = win32com.client.dynamic.Dispatch(rot.GetObject(mk).QueryInterface(pythoncom.IID_IDispatch))
                except Exception: continue
            time.sleep(.3)
        if s.app is None: s.matar(); raise RuntimeError("no arranca")
        for _ in range(25):
            s.ocultar()
            try:
                if val(s.app.StartupProcessCompleted): break
            except Exception: pass
            time.sleep(.3)
        s.app.Visible = False; s.app.UserControl = False; s.ocultar()
        s.app.DocumentVisible(False, 1)
        s.app.SetUserPreferenceToggle(30, True)   # no pisar esa opcion del usuario al cerrar
        s.n = 0; p("arrancado PID", s.proc.pid, "en %.0f s" % (time.time() - t))
    def ajenos(s):
        try: return val(s.app.GetDocumentCount)
        except Exception: return 0
    def matar(s):                       # SOLO mi proceso, por su PID
        if s.proc and s.proc.poll() is None: s.proc.kill(); s.proc.wait(30)
        s.app = None
    def salir(s):
        if s.proc is None: return
        n = s.ajenos()
        if n:                           # alguien ha abierto algo en mi SolidWorks: es suyo, se lo dejo
            p("OJO: hay", n, "documentos que no son mios; dejo esta ventana abierta y visible")
            s.app.Visible = True; s.app.UserControl = True; s.proc = None; s.app = None; return
        t = time.time(); s.limite = t + 12      # si ExitApp no vuelve, el vigia cierra MI PID
        try: val(s.app.ExitApp)
        except Exception as e: p("ExitApp:", str(e)[:80])
        s.app = None; s.limite = None
        try: s.proc.wait(8); p("cerrado en %.0f s" % (time.time() - t))
        except Exception: s.matar(); p("no salia solo; cerrado por mi PID")

def vigia(sw):
    while True:
        time.sleep(1)
        l = sw.limite
        if l and time.time() > l:
            sw.limite = None; p("se pasa de tiempo: cierro mi PID", sw.proc.pid)
            try: sw.proc.kill()
            except Exception: pass

def medir(sw, copia):
    sp = sw.app.GetOpenDocSpec(copia)
    sp.ReadOnly = True; sp.Silent = True;
    d = sw.app.OpenDoc7(sp)
    if d is None: return {"err": sp.Error}
    try:
        r = {"aviso": sp.Warning, "cfg": d.ConfigurationManager.ActiveConfiguration.Name}
        try:
            bd = win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_BSTR, "")
            r["mat"] = d.GetMaterialPropertyName2(r["cfg"], bd)
        except Exception as e: r["mat_err"] = str(e)[:80]
        mp = val(d.Extension.CreateMassProperty)
        if mp is None: r["sin_solido"] = True; return r
        mp.UseSystemUnits = True
        r.update(m=mp.Mass, v=mp.Volume, a=mp.SurfaceArea, d=mp.Density)
        try: r["forzada"] = bool(mp.OverrideMass)
        except Exception: pass
        return r
    finally:
        sw.app.CloseDoc(val(d.GetTitle))

def main():
    pythoncom.CoInitialize()
    F = [json.loads(l) for l in open(LISTA, encoding="utf-8")]
    hechos = {}; ya = set()
    if os.path.exists(SAL):
        for l in open(SAL, encoding="utf-8"):
            try: o = json.loads(l)
            except Exception: continue
            ya.add(o["id"])
            if o.get("h") and "exc" not in o: hechos[o["h"]] = o
    out = open(SAL, "a", encoding="utf-8"); tmp = tempfile.mkdtemp(prefix="alsi_sw_")
    sw = SW(); threading.Thread(target=vigia, args=(sw,), daemon=True).start()
    t0 = time.time(); k = 0; fallos = 0
    try:
        for f in F:
            if f["id"] in ya: continue
            if (FIN and time.time() > FIN) or os.path.exists(PARAR): p("paro: hora o señal"); break
            if shutil.disk_usage(tmp).free < 8e9: p("paro: poco disco"); break
            o = {"id": f["id"]}; t = time.time(); copia = None
            try:
                o["mt"] = int(os.stat(larga(f["ruta"])).st_mtime)
                copia = os.path.join(tmp, "p%d.%s" % (f["id"], f["ruta"].rsplit(".", 1)[1].lower()))
                shutil.copyfile(larga(f["ruta"]), copia); os.chmod(copia, 0o444)
                o["h"] = hashlib.md5(open(copia, "rb").read()).hexdigest()
                o["tc"] = round(time.time() - t, 2)
                prev = hechos.get(o["h"])
                if prev: o.update({x: y for x, y in prev.items() if x not in ("id", "mt", "tc", "to")}, dup=True)
                else:
                    if sw.app is None or sw.n >= CADA or sw.ajenos():
                        if sw.app is not None:
                            sw.salir()
                        sw.arrancar()
                    t = time.time(); sw.limite = t + TOPE
                    o.update(medir(sw, copia)); sw.limite = None; sw.n += 1; fallos = 0
                    o["to"] = round(time.time() - t, 2); hechos[o["h"]] = o
            except OSError as e: sw.limite = None; o["exc"] = "disco: " + str(e)[:120]
            except Exception as e:
                sw.limite = None; o["exc"] = str(e)[:160]; fallos += 1
                p("fallo", f["id"], o["exc"]); sw.matar()
                if fallos >= 8: p("paro: 8 fallos seguidos"); out.write(json.dumps(o) + "\n"); break
            finally:
                if copia and os.path.exists(copia):
                    try: os.chmod(copia, 0o666); os.remove(copia)
                    except OSError: pass
            out.write(json.dumps(o, ensure_ascii=False) + "\n"); out.flush(); k += 1
            if k % 200 == 0: p("%d hechas · %.2f/s" % (k, k / (time.time() - t0)))
    finally:
        sw.limite = None
        try: sw.salir()
        finally:
            shutil.rmtree(tmp, ignore_errors=True); p("FIN", k, "en %.0f s" % (time.time() - t0))
main()
