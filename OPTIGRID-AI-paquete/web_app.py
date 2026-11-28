"""Servidor local de OPTIGRID-AI: la interfaz aparece en el navegador."""
import copy
import json
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import pulp

import asesor_ia

HOST, PORT = "127.0.0.1", 8765
BASE_COST = 422500.0
BASE_EMISSIONS = 2187.5
RENEWABLE = (1, 2)
SOURCES = ["la red tradicional", "la energía solar", "la energía eólica", "la cogeneración a gas"]
SHORT = ["Red", "Solar", "Eólica", "Gas"]
BLOCKS = ["pico", "medio", "valle"]
EPS = 1e-6


# ---------------------------------------------------------------- modelo

def parse(p):
    d = {"demand": [float(v) for v in p["demand"]],
         "costs": [[float(v) for v in row] for row in p["costs"]],
         "caps": [[float(v) for v in row] for row in p["caps"]],
         "emissions": [float(v) for v in p["emissions"]],
         "emission_limit": float(p["emission_limit"]),
         "renewable_min": float(p["renewable_min"])}
    if len(d["demand"]) != 3 or len(d["costs"]) != 4 or len(d["caps"]) != 4 or len(d["emissions"]) != 4 \
            or any(len(a) != 3 for a in d["costs"] + d["caps"]):
        raise ValueError("Revisa las dimensiones: 3 bloques y 4 fuentes.")
    flat = d["demand"] + d["emissions"] + [d["emission_limit"], d["renewable_min"]] + \
        [v for row in d["costs"] + d["caps"] for v in row]
    if any(v < 0 for v in flat):
        raise ValueError("Los parámetros deben ser números mayores o iguales a cero.")
    if sum(d["demand"]) <= 0 or d["renewable_min"] > sum(d["demand"]):
        raise ValueError("La demanda total debe ser positiva y la cuota renovable no puede superar la demanda.")
    return d


def optimize(d, objective="cost"):
    """Resuelve el modelo. objective='emissions' minimiza CO2 en lugar de costo."""
    demand, costs, caps, em = d["demand"], d["costs"], d["caps"], d["emissions"]
    m = pulp.LpProblem("OPTIGRID_AI", pulp.LpMinimize)
    x = pulp.LpVariable.dicts("x", (range(4), range(3)), lowBound=0)
    y = pulp.LpVariable.dicts("y", range(3), lowBound=0)
    for t in range(3):
        m += pulp.lpSum(x[e][t] for e in range(4)) == demand[t], f"demanda_{t}"
        m += y[t] == pulp.lpSum(costs[e][t] * x[e][t] for e in range(4)), f"costo_{t}"
        for e in range(4):
            m += x[e][t] <= caps[e][t], f"cap_{e}_{t}"
    total_em = pulp.lpSum(em[e] * x[e][t] for e in range(4) for t in range(3))
    if objective == "emissions":
        m += total_em
    else:
        m += pulp.lpSum(y[t] for t in range(3))
        m += total_em <= d["emission_limit"] * 1000, "emisiones"
    m += pulp.lpSum(x[e][t] for e in RENEWABLE for t in range(3)) >= d["renewable_min"], "renovable"
    state = pulp.LpStatus[m.solve(pulp.PULP_CBC_CMD(msg=False))]
    if state != "Optimal":
        return {"ok": False, "status": state}
    matrix = [[float(pulp.value(x[e][t]) or 0) for t in range(3)] for e in range(4)]
    block_costs = [sum(costs[e][t] * matrix[e][t] for e in range(4)) for t in range(3)]
    pi = lambda name: float(m.constraints[name].pi or 0) if name in m.constraints else 0.0
    return {"ok": True, "status": state, "matrix": matrix, "block_costs": block_costs,
            "total_cost": sum(block_costs),
            "emissions_tons": sum(em[e] * matrix[e][t] for e in range(4) for t in range(3)) / 1000,
            "renewable_mwh": sum(matrix[e][t] for e in RENEWABLE for t in range(3)),
            "demand_price": [pi(f"demanda_{t}") for t in range(3)],
            "emission_price_ton": -pi("emisiones") * 1000,
            "renewable_price": pi("renovable")}


def solve(p):
    d = parse(p)
    r = optimize(d)
    if not r["ok"]:
        return {"ok": False, "status": r["status"],
                "message": "No existe una solución factible con estos parámetros. Revisa capacidad, emisiones y cuota renovable."}
    total, tons, renew = r["total_cost"], r["emissions_tons"], r["renewable_mwh"]
    saving = BASE_COST - total
    out = {"ok": True, "status": r["status"], "matrix": r["matrix"], "block_costs": r["block_costs"],
           "total_cost": total, "emissions_tons": tons, "renewable_mwh": renew,
           "renewable_pct": 100 * renew / sum(d["demand"]), "saving_usd": saving,
           "saving_pct": 100 * saving / BASE_COST,
           "emissions_reduction_tons": BASE_EMISSIONS - tons,
           "emissions_reduction_pct": 100 * (BASE_EMISSIONS - tons) / BASE_EMISSIONS,
           "emissions_compliant": tons <= d["emission_limit"] + 1e-7,
           "renewable_compliant": renew + 1e-7 >= d["renewable_min"],
           "emission_margin": d["emission_limit"] - tons,
           "marginal_price": r["demand_price"]}
    try:
        out["analysis"] = analyze(d, r)
    except Exception as exc:  # el análisis nunca debe impedir mostrar la solución
        out["analysis"] = {"summary": [f"No se pudo generar el análisis automático: {exc}"], "recommendations": []}
    return out


# ------------------------------------------------- interpretación en lenguaje natural

def usd(v):
    return "$" + f"{v:,.0f}".replace(",", ".")


def num(v, dec=0):
    s = f"{v:,.{dec}f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return s


def join(items):
    items = list(items)
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " y " + items[-1]


def co2_text(delta):
    if abs(delta) < 0.05:
        return "sin cambiar las emisiones"
    return f"{'reduciendo' if delta < 0 else 'aumentando'} las emisiones en {num(abs(delta), 1)} t CO₂"


def scenario(d, fn):
    s = copy.deepcopy(d)
    fn(s)
    return optimize(s)


def analyze(d, r):
    m, costs, caps, demand = r["matrix"], d["costs"], d["caps"], d["demand"]
    base_cost, base_tons = r["total_cost"], r["emissions_tons"]
    summary, recs = [], []
    binding = r["emission_price_ton"] > 0.01

    def eff(e, t):
        """Costo efectivo: precio de compra más el costo sombra del CO2 y menos el valor de la cuota renovable."""
        return costs[e][t] + r["emission_price_ton"] * d["emissions"][e] / 1000 - (r["renewable_price"] if e in RENEWABLE else 0)

    # 1. Cómo se armó el plan en cada bloque
    for t in range(3):
        used = sorted((e for e in range(4) if m[e][t] > 0.5), key=lambda e: costs[e][t])
        parts = [f"{SHORT[e].lower()} ({num(m[e][t])} MWh a {usd(costs[e][t])})" for e in used]
        price = r["demand_price"][t]
        line = f"En {BLOCKS[t]} se cubren {num(demand[t])} MWh con {join(parts)}."
        marginal = [e for e in used if m[e][t] < caps[e][t] - 0.5 and abs(eff(e, t) - price) < 0.01]
        note = " (incluye el costo de respetar el límite de emisiones)" if binding else ""
        if marginal:
            line += f" La fuente que define el precio es {SOURCES[marginal[0]]}: cada MWh extra de demanda cuesta {usd(price)}{note}."
        else:
            line += f" Cada MWh extra de demanda en este bloque costaría {usd(price)}{note}."
        unused = [e for e in range(4) if m[e][t] < 0.5 and caps[e][t] > 0 and eff(e, t) > price + 0.01]
        if unused:
            line += " No se usa " + join(f"{SHORT[e].lower()} ({usd(costs[e][t])}" + ("" if binding else f", {usd(costs[e][t] - price)} más cara") + ")" for e in unused) + "."
        summary.append(line)

    # 2. Restricciones regulatorias
    margin = d["emission_limit"] - base_tons
    surplus = r["renewable_mwh"] - d["renewable_min"]
    renew_binding = surplus < 0.5 and d["renewable_min"] > 0
    if binding:
        summary.append(f"El límite de emisiones está al tope y encarece el plan: cada tonelada adicional permitida "
                       f"ahorraría {usd(r['emission_price_ton'])}.")
    else:
        summary.append(f"El límite de emisiones no condiciona la solución: quedan {num(margin, 1)} t de margen."
                       + ("" if renew_binding else " Las emisiones bajan porque las fuentes limpias ya son las más "
                                                   "baratas, no por obligación."))
    if renew_binding:
        summary.append(f"La cuota renovable está al tope: cada MWh renovable adicional exigido cuesta {usd(r['renewable_price'])}.")
    else:
        summary.append(f"La cuota renovable se supera en {num(surplus)} MWh, así que no condiciona la solución.")

    # 3. Ampliar capacidad de cada fuente saturada
    expansions = {}
    for e in range(4):
        add, gain = [0.0] * 3, [0.0] * 3
        for t in range(3):
            price = r["demand_price"][t]
            if caps[e][t] <= 0 or m[e][t] < caps[e][t] - 0.5 or price - eff(e, t) < 0.01:
                continue  # sin capacidad (p. ej. sol de noche), con capacidad sobrante o sin ahorro
            # solo se reemplaza la fuente que fija el precio del bloque; más allá el ahorro cae
            add[t] = sum(m[o][t] for o in range(4) if o != e and abs(eff(o, t) - price) < 0.01)
            gain[t] = price - eff(e, t)
        if sum(add) < 0.5:
            continue
        s = scenario(d, lambda s: [s["caps"][e].__setitem__(t, s["caps"][e][t] + add[t]) for t in range(3)])
        if not s["ok"] or base_cost - s["total_cost"] < 1:
            continue
        expansions[e] = add
        save, dco2 = base_cost - s["total_cost"], s["emissions_tons"] - base_tons
        where = join(f"{num(add[t])} MWh en {BLOCKS[t]} ({usd(gain[t])} por MWh)" for t in range(3) if add[t] > 0.5)
        recs.append({"type": "capacidad", "title": f"Ampliar {SOURCES[e]}", "saving": save, "co2": dco2,
                     "text": f"{SHORT[e]} está usada al 100 %. Agregar {where} bajaría el costo en {usd(save)} al mes "
                             f"({usd(save * 12)} al año), {co2_text(dco2)}. Ese es el volumen que reemplaza a la fuente "
                             f"más cara de cada bloque; ampliar más ahorra mucho menos. Compara este ahorro con el costo "
                             f"de instalación antes de invertir."
                             + (" Las emisiones siguen en el tope porque el CO₂ que se libera se usa para comprar "
                                "energía más barata." if binding and abs(dco2) < 0.05 else "")})

    # 4. Mover consumo entre bloques
    shifts = []
    for a in range(3):
        for b in range(3):
            if a == b or demand[a] <= 0:
                continue
            q = round(0.1 * demand[a])
            s = scenario(d, lambda s: (s["demand"].__setitem__(a, s["demand"][a] - q),
                                       s["demand"].__setitem__(b, s["demand"][b] + q)))
            if s["ok"]:
                shifts.append((base_cost - s["total_cost"], a, b, q, s["emissions_tons"] - base_tons))
    shifts.sort(reverse=True)
    best_shift = None
    if shifts and shifts[0][0] >= 1:
        save, a, b, q, dco2 = best_shift = shifts[0]
        text = (f"Si la planta reprograma {num(q)} MWh de consumo del bloque {BLOCKS[a]} al {BLOCKS[b]}, el costo baja "
                f"{usd(save)} al mes ({usd(save / q)} por MWh movido), {co2_text(dco2)}.")
        others = [s for s in shifts[1:] if s[0] >= 1 and s[1] != a][:1]
        if others and others[0][0] / others[0][3] < save / q - 0.5:
            o = others[0]
            text += (f" Mover consumo de {BLOCKS[o[1]]} a {BLOCKS[o[2]]} rinde menos ({usd(o[0] / o[3])} por MWh), "
                     "porque también se deja de aprovechar energía barata de ese bloque.")
        elif others:
            o = others[0]
            text += f" Mover consumo de {BLOCKS[o[1]]} a {BLOCKS[o[2]]} rinde lo mismo por MWh."
        if dco2 > 0.05:
            text += " Ojo: ahorra dinero pero aumenta las emisiones."
        recs.append({"type": "demanda", "title": f"Mover consumo de {BLOCKS[a]} a {BLOCKS[b]}", "saving": save,
                     "co2": dco2, "text": text})

    # 5. Qué contratos conviene renegociar
    used = sorted(((m[e][t], e, t) for e in range(4) for t in range(3) if m[e][t] > 0.5 and costs[e][t] >= 5),
                  reverse=True)
    if used:
        qty, e, t = used[0]
        s = scenario(d, lambda s: s["costs"][e].__setitem__(t, s["costs"][e][t] - 5))
        save = base_cost - s["total_cost"] if s["ok"] else 5 * qty
        text = (f"El contrato que más pesa es {SOURCES[e]} en {BLOCKS[t]} ({num(qty)} MWh al mes): cada $1/MWh de "
                f"descuento vale {usd(qty)} al mes. Un descuento de $5/MWh ahorraría {usd(save)} al mes.")
        if len(used) > 1:
            q2, e2, t2 = used[1]
            text += f" Le sigue {SOURCES[e2]} en {BLOCKS[t2]} ({usd(q2)} por cada $1)."
        idle = [f"{SHORT[o].lower()} en {BLOCKS[k]}" for o in range(4) for k in range(3)
                if m[o][k] < 0.5 and caps[o][k] > 0 and eff(o, k) > r["demand_price"][k] + 0.01]
        if idle:
            text += (f" Negociar {join(idle[:3])} no aporta nada mientras su precio no quede por debajo del de la "
                     "fuente que hoy fija el precio en ese bloque.")
        recs.append({"type": "contratos", "title": "Prioridad al renegociar contratos", "saving": save, "co2": 0.0,
                     "text": text})

    # 6. Sensibilidad a un precio del carbono
    def with_carbon(price):
        return scenario(d, lambda s: s.__setitem__("costs", [[c + price * d["emissions"][e] / 1000 for c in row]
                                                               for e, row in enumerate(s["costs"])]))

    def changed(s):
        return not s["ok"] or any(abs(s["matrix"][e][t] - m[e][t]) > 0.5 for e in range(4) for t in range(3))

    if base_tons > 0.05:
        lo, hi, limit_price = 0.0, 500.0, None
        top = with_carbon(hi)
        if changed(top):
            for _ in range(10):
                mid = (lo + hi) / 2
                lo, hi = (lo, mid) if changed(with_carbon(mid)) else (mid, hi)
            limit_price = hi
        exposure = base_tons * 10
        text = (f"El plan emite {num(base_tons, 1)} t CO₂ al mes, así que cada $10 por tonelada de impuesto o precio "
                f"del carbono sumaría {usd(exposure)} al mes.")
        if limit_price is not None:
            after = with_carbon(limit_price + 1)
            moves = []
            if after["ok"]:
                for e in range(4):
                    delta = sum(after["matrix"][e]) - sum(m[e])
                    if abs(delta) > 0.5:
                        moves.append(f"{'más' if delta > 0 else 'menos'} {SHORT[e].lower()}")
            text += (f" La mezcla actual sigue siendo la mejor mientras ese precio no supere ~{usd(limit_price)}/t;"
                     + (f" por encima conviene usar {join(moves)}." if moves else " por encima conviene recalcular."))
        else:
            text += " La mezcla actual sigue siendo la mejor incluso con un precio de $500/t."
        recs.append({"type": "carbono", "title": "Riesgo ante un precio del carbono", "saving": 0.0, "co2": 0.0,
                     "text": text})

    # 7. Cuánto cuesta descarbonizar más con la infraestructura actual
    greenest = optimize(d, objective="emissions")
    if greenest["ok"] and base_tons - greenest["emissions_tons"] > 0.5:
        floor = greenest["emissions_tons"]
        s = scenario(d, lambda s: s.__setitem__("emission_limit", floor + 1e-6))
        if s["ok"]:
            extra, cut = s["total_cost"] - base_cost, base_tons - s["emissions_tons"]
            recs.append({"type": "emisiones", "title": "Límite de descarbonización con la infraestructura actual",
                         "saving": -extra, "co2": -cut,
                         "text": f"Con las capacidades actuales, lo mínimo que se puede emitir son {num(floor, 1)} t CO₂ "
                                 f"al mes. Llegar ahí cuesta {usd(extra)} más al mes ({usd(extra / cut if cut else 0)} "
                                 f"por tonelada evitada). Bajar de ese nivel exige más capacidad renovable o almacenamiento."})

    # 8. Efecto combinado
    if len(expansions) + (1 if best_shift else 0) >= 2:
        def apply_all(s):
            for e, add in expansions.items():
                for t in range(3):
                    s["caps"][e][t] += add[t]
            if best_shift:
                _, a, b, q, _ = best_shift
                s["demand"][a] -= q
                s["demand"][b] += q
        s = scenario(d, apply_all)
        if s["ok"]:
            parts = [f"ampliar {SHORT[e].lower()}" for e in expansions] + \
                    ([f"mover consumo de {BLOCKS[best_shift[1]]} a {BLOCKS[best_shift[2]]}"] if best_shift else [])
            individual = sum(x["saving"] for x in recs if x["type"] in ("capacidad", "demanda"))
            save, dco2 = base_cost - s["total_cost"], s["emissions_tons"] - base_tons
            text = (f"Si se aplican juntas ({join(parts)}), el costo queda en {usd(s['total_cost'])} al mes: "
                    f"{usd(save)} menos ({usd(save * 12)} al año), {co2_text(dco2)}, con "
                    f"{num(100 * s['renewable_mwh'] / sum(s['matrix'][e][t] for e in range(4) for t in range(3)))} % renovable.")
            if individual - save > 1:
                text += (f" Por separado sumarían {usd(individual)}; el total es menor porque varias mejoras "
                         "reemplazan la misma energía cara.")
            recs.append({"type": "combinado", "title": "Mejoras combinadas", "saving": save, "co2": dco2, "text": text})

    return {"summary": summary, "recommendations": recs}


# ---------------------------------------------------------------- servidor

ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
WEB = ROOT / "web"
STATIC_TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
                ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png"}


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, content_type):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code); self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data))); self.send_header("Cache-Control", "no-store")
        self.end_headers(); self.wfile.write(data)

    def json(self, code, obj):
        self.send(code, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/health": self.send(200, "ok", "text/plain"); return
        if path == "/ia/estado": self.json(200, asesor_ia.estado()); return
        name = "index.html" if path == "/" else path.lstrip("/")
        # solo archivos sueltos de web/ con extensión conocida: evita salir de la carpeta
        if "/" in name or "\\" in name or ".." in name or Path(name).suffix not in STATIC_TYPES:
            self.send(404, "No encontrado", "text/plain"); return
        try: data = (WEB / name).read_bytes()
        except FileNotFoundError: self.send(404 if name != "index.html" else 500, f"No se encontró web/{name}", "text/plain; charset=utf-8"); return
        self.send(200, data, STATIC_TYPES[Path(name).suffix])

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ("/solve", "/ia/recomendar"): self.send(404, "No encontrado", "text/plain"); return
        try:
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            result = solve(payload)
        except Exception as exc:
            self.json(400, {"ok": False, "message": str(exc)}); return
        if path == "/solve":
            self.json(200, result); return
        # /ia/recomendar: la IA redacta a partir de lo que calculó el optimizador
        if not result["ok"]:
            self.json(200, {"ok": False, "message": result["message"]}); return
        try:
            self.json(200, asesor_ia.recomendar(parse(payload), result))
        except asesor_ia.ErrorIA as exc:
            self.json(200, {"ok": False, "message": str(exc)})
        except Exception as exc:  # nunca debe tumbar el servidor
            self.json(200, {"ok": False, "message": f"Error inesperado al consultar la IA: {exc}"})

    def log_message(self, *_): pass


def main():
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    threading.Timer(0.8, lambda: webbrowser.open(f"http://{HOST}:{PORT}")).start()
    print(f"OPTIGRID-AI está abierto en http://{HOST}:{PORT}. Cierra esta ventana para salir.")
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()


if __name__ == "__main__": main()
