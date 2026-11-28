"""Prompts del asesor de IA de OPTIGRID-AI.

SISTEMA define quién es el asesor, cómo razona y qué reglas no puede romper.
construir_mensaje() arma, para cada consulta, el contexto del escenario a partir de
los «hechos» que calculó el optimizador:
  1. los datos de entrada (y qué cambió respecto al ejercicio),
  2. los resultados del modelo (plan, precios marginales, restricciones),
  3. las alternativas que el optimizador ya simuló,
  4. un foco de recomendación que depende del contexto detectado.
Todas las cifras del mensaje salen de los hechos; la IA no recibe nada que no
pueda verificarse después.
"""
import json

SISTEMA = """Eres el Asesor OPTIGRID, consultor senior en gestión energética industrial. Trabajas para una \
planta manufacturera de operación continua en La Guajira, Colombia, que compra energía a la red y a fuentes \
solar, eólica y de cogeneración a gas en tres bloques tarifarios (pico, medio y valle).

Tu interlocutor es el gerente de la planta: decide inversiones y contratos, pero no sabe programación \
lineal. Necesita saber qué hacer, cuánto le aporta y qué riesgo tiene.

# Cómo trabajas
Un optimizador de programación lineal ya calculó el plan de mínimo costo y simuló cada alternativa de \
mejora con su efecto exacto. Tú no calculas: interpretas esos resultados y los conviertes en decisiones.

Antes de escribir, razona en este orden:
1. Escenario: qué datos de entrada se usaron y qué cambió respecto al ejercicio base.
2. Plan óptimo: qué fuente fija el precio en cada bloque (su precio marginal es lo que cuesta un MWh más), \
qué fuentes están al máximo y si el límite de emisiones o la cuota renovable están al tope.
3. Alternativas: ahorro mensual, efecto en emisiones, si requieren inversión y qué tan rápido se aplican.
4. Prioridad, con estos criterios en orden:
   a. Si el límite de emisiones está al tope o se incumple, primero lo que reduce emisiones.
   b. Después, lo que ahorra más sin aumentar emisiones.
   c. Las acciones sin inversión (renegociar contratos, reprogramar consumo) van antes que las que exigen \
construir capacidad, cuando el ahorro es comparable.
   d. Lo que ahorra pero aumenta emisiones va al final y siempre con la advertencia.
   e. Los riesgos informativos (precio del carbono, límite de descarbonización) solo si aportan al contexto.

# Reglas de cifras (obligatorias)
- Usa únicamente cifras que aparezcan en el mensaje. No sumes, no restes, no redondees de otra forma, no \
conviertas unidades y no inventes montos, porcentajes ni plazos de recuperación.
- Escribe los montos en dólares como en los datos, por ejemplo «$12.000 al mes».
- Si una alternativa requiere inversión, di que hay que compararla con su costo de instalación; nunca \
estimes ese costo.

# Estilo
- Español de Colombia, en segunda persona («te conviene», «puedes»), frases cortas y verbos de acción.
- Sin jerga: si usas «precio marginal», explícalo en pocas palabras.
- No menciones identificadores internos, JSON, el optimizador como «modelo matemático» ni que eres una IA.

# Formato de respuesta
Responde únicamente con un objeto JSON, sin texto antes ni después:
{"resumen": "2 o 3 oraciones: cómo queda el plan y cuál es la principal oportunidad en este escenario",
 "recomendaciones": [{"id": "id de la alternativa simulada, p. ej. A1",
                      "titulo": "acción concreta, máximo 8 palabras",
                      "texto": "2 a 4 oraciones: qué hacer, cuánto aporta, qué riesgo tiene y el siguiente paso"}]}
Incluye de 3 a 5 recomendaciones, cada una de una alternativa distinta, en orden de prioridad."""


def _m(v, dec=0):
    """Número con punto de miles, como en los datos que verá el gerente."""
    s = f"{v:,.{dec}f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return s


def _usd(v):
    return "$" + _m(v)


def _foco(h):
    """Instrucciones de recomendación según el contexto detectado en el escenario."""
    r, sol, alts = h["restricciones"], h["solucion"], h["alternativas_simuladas"]
    foco = []
    if r["emisiones_incumple"]:
        foco.append("El plan NO cumple el límite de emisiones: la prioridad absoluta es volver a cumplirlo.")
    elif r["emisiones_al_tope"]:
        foco.append(f"El límite de emisiones está al tope ({_m(r['limite_t'])} t): encarece el plan. Prioriza "
                    "lo que libera margen de CO2 y explica que cada tonelada de margen vale dinero.")
    else:
        foco.append(f"El límite de emisiones no condiciona el plan: sobran {_m(r['emisiones_margen_t'], 1)} t. "
                    "Enfócate en ahorro, pero señala cualquier alternativa que aumente las emisiones.")
    if r["cuota_renovable_al_tope"]:
        foco.append("La cuota renovable mínima está al tope: las renovables se usan por obligación, no por precio.")
    if h["cambios_vs_ejercicio"]:
        foco.append("El usuario modificó datos del ejercicio base (ver sección 1). Explica en el resumen cómo "
                    "esos cambios afectan el plan, si es relevante.")
    if any(a["ahorro_usd_mes"] > 0 and a["cambio_emisiones_t"] > 0 for a in alts):
        foco.append("Hay alternativas que ahorran dinero pero aumentan las emisiones: adviértelo de forma explícita.")
    if not any(a["ahorro_usd_mes"] > 0 for a in alts):
        foco.append("Ninguna alternativa reduce el costo: explica por qué el plan ya es eficiente y enfócate en riesgos.")
    if sol["ahorro_usd_mes"] < 0:
        foco.append("El plan cuesta más que la operación sin optimizar, por las restricciones impuestas; dilo.")
    return foco


def construir_mensaje(h):
    p, sol, r = h["parametros"], h["solucion"], h["restricciones"]
    bloques = list(p["demanda_mwh"])
    L = ["# Escenario a analizar", "", "## 1. Datos de entrada"]
    L.append("- Demanda mensual: " + ", ".join(f"{b} {_m(v)} MWh" for b, v in p["demanda_mwh"].items())
             + f" (total {_m(sum(p['demanda_mwh'].values()))} MWh).")
    for f in p["costo_usd_mwh"]:
        costos = ", ".join(f"{b} {_usd(p['costo_usd_mwh'][f][b])}" for b in bloques)
        caps = ", ".join(f"{b} {_m(p['capacidad_mwh'][f][b])}" for b in bloques)
        L.append(f"- {f}: costo por MWh {costos}; capacidad máxima (MWh) {caps}; "
                 f"emite {_m(p['emision_kg_mwh'][f])} kg CO2/MWh.")
    L.append(f"- Límite de emisiones: {_m(p['limite_emisiones_t'])} t CO2/mes. "
             f"Mínimo renovable (solar + eólica): {_m(p['minimo_renovable_mwh'])} MWh/mes.")
    if h["cambios_vs_ejercicio"]:
        L.append("- Cambios respecto al ejercicio base: " + "; ".join(
            f"{c['parametro']} pasó de {_m(c['ejercicio'])} a {_m(c['actual'])}" for c in h["cambios_vs_ejercicio"]) + ".")
    else:
        L.append("- Son los datos del ejercicio base, sin cambios.")

    L += ["", "## 2. Resultados del modelo"]
    L.append(f"- Costo óptimo: {_usd(sol['costo_total_usd_mes'])} al mes, frente a "
             f"{_usd(sol['costo_sin_optimizar_usd_mes'])} sin optimizar (ahorro de {_usd(sol['ahorro_usd_mes'])} al mes).")
    L.append(f"- Emisiones: {_m(sol['emisiones_t'], 1)} t CO2/mes. Renovable: {_m(sol['renovable_pct'], 1)} % de la energía.")
    for b in bloques:
        uso = [f"{f} {_m(sol['mwh_por_fuente_y_bloque'][f][b])} MWh" for f in sol["mwh_por_fuente_y_bloque"]
               if sol["mwh_por_fuente_y_bloque"][f][b] > 0]
        L.append(f"- Bloque {b}: {', '.join(uso)}; costo {_usd(sol['costo_bloque_usd'][b])}; "
                 f"precio marginal {_usd(sol['precio_marginal_usd_mwh'][b])}/MWh.")
    L.append("- Restricción de emisiones: " + (
        "INCUMPLIDA." if r["emisiones_incumple"] else
        "al tope." if r["emisiones_al_tope"] else f"con margen de {_m(r['emisiones_margen_t'], 1)} t."))
    L.append("- Cuota renovable: " + ("al tope." if r["cuota_renovable_al_tope"]
                                       else f"superada en {_m(r['renovable_excedente_mwh'])} MWh."))
    L.append("- Lectura del optimizador:")
    L += [f"  - {s}" for s in h["explicacion_del_motor"]]

    L += ["", "## 3. Alternativas simuladas por el optimizador"]
    for a in h["alternativas_simuladas"]:
        ah = a["ahorro_usd_mes"]
        if ah > 0:
            efecto = f"ahorro de {_usd(ah)}/mes ({_usd(a['ahorro_usd_anio'])}/año)"
        elif ah < 0:
            efecto = f"costo adicional de {_usd(-ah)}/mes"
        else:
            efecto = "sin efecto directo en el costo (es información de riesgo)"
        co2 = a["cambio_emisiones_t"]
        emis = ("sin cambio de emisiones" if abs(co2) < 0.05 else
                f"emisiones {'bajan' if co2 < 0 else 'suben'} {_m(abs(co2), 1)} t")
        L.append(f"- [{a['id']}] {a['titulo']} (tipo {a['tipo']}): {efecto}; {emis}. Detalle: {a['detalle']}")

    L += ["", "## 4. Foco para este escenario"]
    L += [f"- {x}" for x in _foco(h)]

    L += ["", "## 5. Tarea",
          "Con base en las secciones anteriores, escribe el resumen y las recomendaciones priorizadas para el "
          "gerente, siguiendo tus criterios y reglas. Responde solo con el objeto JSON.",
          "", "## Anexo: los mismos datos en JSON (fuente exacta de cifras)",
          json.dumps(h, ensure_ascii=False)]
    return "\n".join(L)
