# -*- coding: utf-8 -*-
"""Corrige el peso de las piezas con el que calcula SolidWorks (22/12/2026).

    python recalcular_pesos.py lista   <carpeta> [procesos]   qué piezas leer, por prioridad
    python lector_pesos_sw.py  <carpeta>/lista_1.jsonl <carpeta>/salida_1.jsonl <log> [segundos]
    python recalcular_pesos.py aplicar <carpeta> [--escribir] sin --escribir solo cuenta

Por qué: muchos archivos llevan guardado el peso de la plantilla o de la pieza
de la que se copiaron (ESTADO.md §6.5). El lector abre una COPIA LOCAL en un
SolidWorks propio, sin guardar nada, y aquí se decide qué se cambia. Todo cambio
deja su valor anterior en cambios_*.csv para poder deshacerlo.
"""
import collections
import glob
import json
import os
import statistics
import sys
import time

from models import (DENSIDAD_MAX, DENSIDAD_MIN, DENSIDAD_SIN_MATERIAL, MASA_MAX_KG,
                    fisicas_creibles)


def clave_material(texto):
    """'  st-37 ' y 'ST-37' son el mismo material; '' y '--' no son ninguno."""
    t = " ".join(str(texto or "").upper().split())
    return "" if t in ("", "--", "-") or "SW-MATERIAL" in t else t


def _numero(x):
    try:
        x = float(x)
        return x if x == x and x > 0 else None
    except (TypeError, ValueError):
        return None


def es_agua(m, v):
    return DENSIDAD_SIN_MATERIAL[0] <= m / v <= DENSIDAD_SIN_MATERIAL[1]


def aprender_densidades(pares, minimo=30, margen=0.03, acuerdo=0.90):
    """{material escrito: densidad}, medida en las piezas que SÍ lo tienen asignado.
    Solo vale si hay bastantes y casi todas dan lo mismo."""
    grupos = collections.defaultdict(list)
    for escrito, o in pares:
        k, m, v = clave_material(escrito), _numero(o.get("m")), _numero(o.get("v"))
        if k and m and v and str(o.get("mat") or "").strip() and not o.get("forzada") \
                and DENSIDAD_MIN < m / v < DENSIDAD_MAX and v > 1e-6:
            grupos[k].append(m / v)
    sal = {}
    for k, ds in grupos.items():
        med = statistics.median(ds)
        if len(ds) >= minimo and sum(abs(d - med) <= margen * med for d in ds) >= acuerdo * len(ds):
            sal[k] = med
    return sal


def decidir(actual, escrito, o, densidades):
    """actual: (masa, volumen, área) del índice. o: lo que ha leído SolidWorks.
    Devuelve (acción, (masa, volumen, área)); acción:
      'igual' · 'nada' (no se sabe) · 'poner' · 'forzado' · 'calculado' · 'vaciar'"""
    m0, v0, _a0 = actual
    m, v, a = _numero(o.get("m")), _numero(o.get("v")), _numero(o.get("a"))
    if "exc" in o or "err" in o or not v:
        return "nada", actual
    if o.get("forzada"):                          # peso escrito a mano por un técnico
        if not m or m > MASA_MAX_KG:
            return "nada", actual
        accion, nuevo = "forzado", (m, v, a)
    elif not m:
        return "nada", actual
    else:
        asignado = bool(str(o.get("mat") or "").strip())
        if fisicas_creibles(m, v, a)[0] or (asignado and es_agua(m, v) and m <= MASA_MAX_KG):
            accion, nuevo = "poner", (m, v, a)
        elif not es_agua(m, v) or _numero(o.get("d")) == 1.0:
            return "nada", actual                 # densidades raras: no se sabe, no se toca
        elif clave_material(escrito) in densidades \
                and v * densidades[clave_material(escrito)] <= MASA_MAX_KG:
            accion, nuevo = "calculado", (v * densidades[clave_material(escrito)], v, a)
        elif m0 and v0 and abs(v0 - v) > max(1e-6, 0.02 * v):
            return "vaciar", (None, None, None)   # el del índice es de otra forma: falso
        else:
            return "nada", actual
    if m0 and abs(nuevo[0] - m0) <= max(2e-6, 0.002 * m0):
        return "igual", actual
    return accion, nuevo


# ---------------------------------------------------------------------------
def conectar(solo_lectura=True):
    import psycopg2
    from models import PG_CONFIG
    c = psycopg2.connect(**PG_CONFIG)
    if solo_lectura:
        c.set_session(readonly=True)
    return c


def hacer_lista(carpeta, procesos=1):
    os.makedirs(carpeta, exist_ok=True)
    c = conectar()
    cu = c.cursor()
    cu.execute("""SELECT id, nombre_archivo, ruta_completa, COALESCE(anio, 0), tamano_bytes,
                         sw_masa_kg, sw_volumen_m3, sw_area_m2
                  FROM buscador.archivos WHERE lower(extension) = '.sldprt'""")
    filas = cu.fetchall()
    c.close()
    nombres = collections.defaultdict(set)
    for f in filas:
        if f[5]:
            nombres[f[5:8]].add(f[1].upper())

    def prioridad(f):
        reciente = f[3] >= 2019 or f[3] == 0
        if not f[5]:
            return 0 if reciente else 2
        n = len(nombres[f[5:8]])
        return 1 if n >= 5 else 3 if n >= 2 else 4
    filas.sort(key=lambda f: (prioridad(f), -f[3], f[0]))
    import zlib
    sal = [open(os.path.join(carpeta, "lista_%d.jsonl" % (i + 1)), "w", encoding="utf-8")
           for i in range(procesos)]
    for f in filas:                               # las copias de una pieza, al mismo proceso
        i = zlib.crc32(("%s|%s" % (f[1].upper(), f[4])).encode("utf-8")) % procesos
        sal[i].write(json.dumps({"id": f[0], "ruta": f[2]}, ensure_ascii=False) + "\n")
    for x in sal:
        x.close()
    print("piezas:", len(filas), "·", dict(sorted(collections.Counter(map(prioridad, filas)).items())))


def aplicar(carpeta, escribir=False, conexion=None, pausa=0.1):
    """Decide y (con escribir) guarda. Solo toca una fila si el archivo es el mismo
    que se leyó y su peso no ha cambiado entretanto. Devuelve las cuentas."""
    leidos = {}
    for ruta in sorted(glob.glob(os.path.join(carpeta, "salida_*.jsonl"))):
        for linea in open(ruta, encoding="utf-8"):
            try:
                o = json.loads(linea)
                leidos[o["id"]] = o
            except ValueError:
                continue                          # última línea a medias
    c = conexion or conectar(solo_lectura=not escribir)
    cu = c.cursor()
    cu.execute("""SELECT id, nombre_archivo, sw_material, ultima_modificacion,
                         sw_masa_kg, sw_volumen_m3, sw_area_m2
                  FROM buscador.archivos WHERE id = ANY(%s)""", (list(leidos),))
    filas = cu.fetchall()
    dens = aprender_densidades((f[2], leidos[f[0]]) for f in filas)
    cuentas, cambios = collections.Counter(), []
    for f in filas:
        o = leidos[f[0]]
        if o.get("mt") is None or f[3] is None or int(f[3]) != int(o["mt"]):
            cuentas["cambiado desde que se leyó"] += 1
            continue
        accion, nuevo = decidir(f[4:7], f[2], o, dens)
        cuentas[accion + (" (no tenía)" if accion in ("poner", "forzado", "calculado") and not f[4] else "")] += 1
        if accion not in ("igual", "nada"):
            nuevo = tuple(None if x is None else round(x, d) for x, d in zip(nuevo, (6, 9, 6)))
            cambios.append((f[0], f[1], accion, f[3]) + tuple(f[4:7]) + nuevo)
    if escribir and cambios:
        cu.execute("SET lock_timeout = '5s'")
        with open(os.path.join(carpeta, "cambios_%s.csv" % time.strftime("%Y%m%d_%H%M%S")),
                  "w", encoding="utf-8") as reg:
            reg.write("id;accion;masa_antes;vol_antes;area_antes;masa;vol;area\n")
            for i in range(0, len(cambios), 200):
                hechos = []
                for x in cambios[i:i + 200]:
                    cu.execute("""UPDATE buscador.archivos
                                  SET sw_masa_kg = %s, sw_volumen_m3 = %s, sw_area_m2 = %s
                                  WHERE id = %s AND ultima_modificacion = %s
                                    AND sw_masa_kg IS NOT DISTINCT FROM %s""",
                               x[7:10] + (x[0], x[3], x[4]))
                    if cu.rowcount:
                        hechos.append(x)
                reg.writelines(";".join("" if y is None else str(y) for y in (x[0], x[2]) + x[4:]) + "\n"
                               for x in hechos)
                reg.flush()
                c.commit()
                cuentas["ESCRITOS"] += len(hechos)
                time.sleep(pausa)
    if conexion is None:
        c.close()
    return cuentas, dens, cambios


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if len(sys.argv) >= 3 and sys.argv[1] == "lista":
        hacer_lista(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 1)
    elif len(sys.argv) >= 3 and sys.argv[1] == "aplicar":
        cu_, de_, ca_ = aplicar(sys.argv[2], "--escribir" in sys.argv)
        for k_, n_ in cu_.most_common():
            print("  %-32s %d" % (k_, n_))
        print("densidades:", {k_: round(d_) for k_, d_ in sorted(de_.items())})
    else:
        print(__doc__)
