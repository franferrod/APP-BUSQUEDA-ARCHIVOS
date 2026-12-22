# -*- coding: utf-8 -*-
"""Pruebas del recálculo de pesos con SolidWorks (22/12/2026).

    python pruebas_pesos.py

No abre SolidWorks: las lecturas son de mentira, con los números de piezas reales.
La BD es la real con un ORIGEN SINTÉTICO, que se borra al acabar.
"""
import inspect
import json
import os
import shutil
import sys
import tempfile

os.environ.setdefault("ALSI_SIN_PREFERENCIAS", "1")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
RAIZ = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, RAIZ)
os.chdir(RAIZ)

import psycopg2                                        # noqa: E402
import poblar_propiedades as pp                        # noqa: E402
import recalcular_pesos as rp                          # noqa: E402
import reindexar_diario as rd                          # noqa: E402
from models import PG_CONFIG                           # noqa: E402

ORIGEN = "PRUEBA_PESOS"
FALLOS, TOTAL = [], [0]
NADA = (None, None, None)
DENS = {"ST-37": 7800.0}


def comprobar(texto, condicion, detalle=""):
    TOTAL[0] += 1
    if not condicion:
        FALLOS.append(texto)
    print("  %-66s %s%s" % (texto, "OK" if condicion else "FALLO", ("  · " + str(detalle)) if detalle else ""))


def lec(m, v, a=0.1, mat="", **k):
    return dict(m=m, v=v, a=a, d=k.pop("d", m / v if v else 0), mat=mat, **k)


def probar_decidir():
    print("\n-- 1. QUÉ SE HACE CON CADA LECTURA")
    d = lambda act, esc, o: rp.decidir(act, esc, o, DENS)
    comprobar("sin peso y con material: lo gana", d(NADA, "ST-37", lec(2.4329, 2.4329 / 7800, mat="ST-37"))[0] == "poner")
    x = d((12.39552, 0.004608, 4.6), None, lec(2.9129, 2.9129 / 2690, mat="ALU"))
    comprobar("el perfil de 12,4 kg pasa a 2,91", x[0] == "poner" and x[1][0] == 2.9129)
    comprobar("si coincide no se escribe", d((4.8612, 0.000623, 1), "F1", lec(4.86121, 0.00062323, mat="F1"))[0] == "igual")
    comprobar("sin material en ningún sitio: no se inventa", d(NADA, None, lec(1.0, 0.001)) == ("nada", NADA))
    comprobar("'--' no es un material", d(NADA, "--", lec(1.0, 0.001))[0] == "nada")
    x = d(NADA, " st-37 ", lec(1.0, 0.001))
    comprobar("material solo escrito: volumen real × su densidad", x[0] == "calculado" and abs(x[1][0] - 7.8) < 1e-9)
    comprobar("material escrito sin densidad medida: no se inventa", d(NADA, "RARO", lec(1.0, 0.001))[0] == "nada")
    comprobar("peso del índice de otra forma y sin material: fuera",
              d((12.4, 0.0046, 4), None, lec(1.0, 0.001)) == ("vaciar", NADA))
    comprobar("si el volumen sí cuadra, se respeta", d((7.8, 0.001, 4), None, lec(1.0, 0.001))[0] == "nada")
    x = d(NADA, None, lec(0.25, 0.0027, forzada=True, d=1.0))
    comprobar("peso puesto a mano por un técnico: vale", x[0] == "forzado" and x[1][0] == 0.25)
    comprobar("plástico de densidad 1000 con material asignado: vale",
              d(NADA, None, lec(1.05, 0.001, mat="PA6"))[0] == "poner")
    comprobar("densidad 1 a medias: no se toca", d((103.9, 0.0216, 4), None, lec(22.02, 0.02202, d=1.0))[0] == "nada")
    for que, o in (("error al abrir", {"err": 2}), ("excepción", {"exc": "x"}), ("sin sólido", {"sin_solido": True}),
                   ("masa cero", lec(0.0, 1e-6)), ("volumen cero", lec(0.0, 0.0)), ("NaN", lec(float("nan"), 0.001)),
                   ("373 toneladas", lec(373000.0, 48.0, mat="ST-37")),
                   ("densidad imposible", lec(90.0, 0.001, mat="X"))):
        comprobar("%s: no se toca" % que, d((5.0, 0.001, 1), "ST-37", o) == ("nada", (5.0, 0.001, 1)))


def probar_densidades():
    print("\n-- 2. LAS DENSIDADES SE MIDEN, NO SE SUPONEN")
    ok = [("ST-37", lec(7.8, 0.001, mat="ST-37"))] * 40
    comprobar("40 piezas iguales: vale", rp.aprender_densidades(ok) == {"ST-37": 7800.0})
    comprobar("con 10 no basta", rp.aprender_densidades(ok[:10]) == {})
    mezcla = ok[:20] + [("ST-37", lec(1.3, 0.001, mat="PVC"))] * 20
    comprobar("si no se ponen de acuerdo, no vale", rp.aprender_densidades(mezcla) == {})
    comprobar("las que no tienen material asignado no cuentan",
              rp.aprender_densidades([("ST-37", lec(1.0, 0.001))] * 40) == {})


def fila(cu, r):
    cu.execute("SELECT sw_masa_kg, sw_volumen_m3, sw_area_m2 FROM buscador.archivos WHERE ruta_completa = %s", (r,))
    return cu.fetchone()


def probar_base(cn, cu, tmp):
    print("\n-- 3. CON LA BASE (origen sintético)")
    rutas = {}
    for n in ("sin", "mala", "cambiada", "tocada", "buena"):
        r = os.path.join(tmp, "CLI", "26996 PESOS", "001 A", "MECANICA", "26996.%s.SLDPRT" % n)
        os.makedirs(os.path.dirname(r), exist_ok=True)
        with open(r, "wb") as f:
            f.write(b"x")
        rutas[n] = r
    md = rd.extraer_metadata_proyecto(os.path.dirname(rutas["sin"]), tmp)
    viejo = {"__MASA_KG__": "12.39552", "__VOLUMEN_M3__": "0.004608", "__AREA_M2__": "4.609536"}
    up = lambda n, p: rd.upsert_archivo(cu, os.path.basename(rutas[n]), ORIGEN, md, rutas[n], os.stat(rutas[n]), dict(p))
    for n in rutas:
        up(n, {} if n == "sin" else viejo)
    cn.commit()
    cu.execute("SELECT ruta_completa, id, ultima_modificacion FROM buscador.archivos WHERE origen = %s", (ORIGEN,))
    ids = {r: (i, m) for r, i, m in cu.fetchall()}
    carpeta = os.path.join(tmp, "lecturas")
    os.makedirs(carpeta)
    with open(os.path.join(carpeta, "salida_1.jsonl"), "w", encoding="utf-8") as f:
        for n, r in rutas.items():
            m, v = (12.39552, 0.004608) if n == "buena" else (2.9129, 0.00108286)
            f.write(json.dumps(dict(lec(m, v, 1.5, mat="ALU"), id=ids[r][0],
                                    mt=ids[r][1] - (5 if n == "cambiada" else 0))) + "\n")
        f.write('{"id": 1, "m"')                  # línea a medias, como tras un corte
    cuentas, _d, cambios = rp.aplicar(carpeta, False, cn)
    comprobar("sin --escribir no toca nada", fila(cu, rutas["mala"])[0] == 12.39552 and len(cambios) == 3, dict(cuentas))
    # entre decidir y guardar, el pase cambia una: no hay que pisarla
    original = rp.decidir

    def decidir_y_tocar(*a):
        cu.execute("UPDATE buscador.archivos SET sw_masa_kg = 99 WHERE ruta_completa = %s", (rutas["tocada"],))
        return original(*a)
    rp.decidir = decidir_y_tocar
    try:
        cuentas, _d, _c = rp.aplicar(carpeta, True, cn, pausa=0)
    finally:
        rp.decidir = original
    comprobar("la que no tenía peso lo gana", fila(cu, rutas["sin"]) == (2.9129, 0.00108286, 1.5), fila(cu, rutas["sin"]))
    comprobar("la equivocada se corrige", fila(cu, rutas["mala"])[0] == 2.9129)
    comprobar("si el archivo cambió desde que se leyó, no se toca", fila(cu, rutas["cambiada"])[0] == 12.39552)
    comprobar("si el pase la cambió entretanto, no se pisa", fila(cu, rutas["tocada"])[0] == 99)
    comprobar("la que ya estaba bien sigue igual", fila(cu, rutas["buena"])[0] == 12.39552)
    comprobar("las cuentas dicen lo escrito de verdad", cuentas["ESCRITOS"] == 2, dict(cuentas))
    csv = [x for x in os.listdir(carpeta) if x.startswith("cambios_")]
    lineas = open(os.path.join(carpeta, csv[0]), encoding="utf-8").read().splitlines()
    comprobar("queda apuntado el valor de antes, solo de lo escrito", len(lineas) == 3
              and any(";12.39552;" in x for x in lineas))

    print("\n-- 4. EL PASE NO DESHACE LO CORREGIDO")
    up("mala", viejo)
    cn.commit()
    comprobar("archivo sin cambios: el pase respeta el peso corregido", fila(cu, rutas["mala"]) == (2.9129, 0.00108286, 1.5))
    cu.execute(pp.UPDATE_SQL, (None,) * 14 + (12.39552, 0.004608, 4.609536, ids[rutas["mala"]][0]))
    comprobar("el relleno de las 23:30 tampoco lo pisa", fila(cu, rutas["mala"])[0] == 2.9129)
    with open(rutas["mala"], "wb") as f:
        f.write(b"guardada otra vez, con otra medida")
    up("mala", {"__MASA_KG__": "3.5", "__VOLUMEN_M3__": "0.0013", "__AREA_M2__": "2"})
    comprobar("archivo guardado otra vez: entra el peso nuevo", fila(cu, rutas["mala"]) == (3.5, 0.0013, 2.0))
    up("mala", {})
    comprobar("una pasada sin datos no borra el peso", fila(cu, rutas["mala"])[0] == 3.5)
    cn.commit()


def probar_lector():
    print("\n-- 5. EL LECTOR NO PUEDE TOCAR NADA AJENO (se mira su código)")
    t = open(os.path.join(RAIZ, "lector_pesos_sw.py"), encoding="utf-8").read()
    for malo in ("Save", "taskkill", "CloseAllDocuments", "GetActiveObject", "psycopg2", "UPDATE "):
        comprobar("no usa %s" % malo.strip(), malo not in t)
    comprobar("abre en solo lectura", "sp.ReadOnly = True" in t)
    comprobar("abre la copia local, no la ruta del NAS", "medir(sw, copia)" in t and "shutil.copyfile" in t)
    comprobar("aplicar() no escribe si no se le pide",
              inspect.signature(rp.aplicar).parameters["escribir"].default is False)


def main():
    probar_decidir()
    probar_densidades()
    probar_lector()
    tmp = os.path.realpath(tempfile.mkdtemp(prefix="alsi_pesos_"))
    cn = psycopg2.connect(**PG_CONFIG)
    cu = cn.cursor()
    try:
        probar_base(cn, cu, tmp)
    finally:
        cn.rollback()
        cu.execute("DELETE FROM buscador.archivos WHERE origen = %s", (ORIGEN,))
        cn.commit()
        cu.execute("SELECT count(*) FROM buscador.archivos WHERE origen = %s", (ORIGEN,))
        comprobar("no queda ni una fila de prueba en la BD", cu.fetchone()[0] == 0)
        cn.close()
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n  TOTAL: %d de %d" % (TOTAL[0] - len(FALLOS), TOTAL[0]))
    for f in FALLOS:
        print("    FALLO:", f)
    return 1 if FALLOS else 0


if __name__ == "__main__":
    sys.exit(main())
