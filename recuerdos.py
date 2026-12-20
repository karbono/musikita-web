"""Resúmenes de escucha en el calendario local del servidor."""
from collections import Counter
from datetime import date

import porusuario


def resumen(filas):
    artistas, temas, dias = Counter(), Counter(), set()
    for dia, creditos, titulo in filas:
        dias.add(dia)
        nombres = list(dict.fromkeys(porusuario.partir_artistas(creditos or "")))
        artistas.update(nombres)
        if titulo and nombres:
            temas[(" • ".join(nombres), titulo)] += 1
    return {
        "escuchas": len(filas), "dias": len(dias),
        "artistas": [{"nombre": a, "veces": n} for a, n in artistas.most_common(10)],
        "temas": [{"artista": a, "titulo": t, "veces": n}
                  for (a, t), n in temas.most_common(10)],
    }


def calcular(con, user, fecha):
    if user != porusuario.ADMIN and "usuario" not in porusuario.columnas(con, "escuchas"):
        return {k: resumen([]) for k in ("mes", "anio", "efemerides")}
    filtro, params = porusuario.filtro_escuchas(con, user)
    anio, mes, anteriores = [], [], []
    # SQLite ignora fechas inválidas. Solo se materializan el año y los aniversarios.
    sql = f"""SELECT date(ts,'unixepoch','localtime') AS dia_local, artistas, titulo
              FROM escuchas WHERE ({filtro}) AND dia_local <= ?
              AND (dia_local >= ? OR substr(dia_local,6) = ?) ORDER BY ts DESC"""
    hasta = fecha.isoformat()
    for valor, creditos, titulo in con.execute(
            sql, (*params, hasta, fecha.replace(month=1, day=1).isoformat(), hasta[5:])):
        if valor.startswith("0000"):
            continue
        dia = date.fromisoformat(valor)
        fila = (dia, creditos, titulo)
        if dia.year == fecha.year:
            anio.append(fila)
            if dia.month == fecha.month:
                mes.append(fila)
        elif (dia.month, dia.day) == (fecha.month, fecha.day):
            anteriores.append(fila)
    return {"mes": resumen(mes), "anio": resumen(anio), "efemerides": resumen(anteriores)}
