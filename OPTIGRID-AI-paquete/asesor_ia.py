"""Asesor de IA en la nube para OPTIGRID-AI.

Envía a un servicio compatible con la API de OpenAI (Groq, OpenRouter, OpenAI...)
los hechos que calculó el optimizador y le pide que redacte y priorice las
recomendaciones. La IA no calcula cifras: solo puede usar las que recibe. Cada
monto en dólares de su respuesta se contrasta con los hechos y, si no aparece,
la recomendación se marca como "cifras sin verificar".

Configuración: un archivo .env junto a la aplicación (plantilla en .env.example)
o variables de entorno del sistema, que tienen prioridad sobre el .env:
  OPTIGRID_IA_PROVEEDOR  groq u openrouter (define URL y modelo por defecto)
  OPTIGRID_IA_URL        URL base, p. ej. https://openrouter.ai/api/v1
  OPTIGRID_IA_MODELO     nombre del modelo en ese servicio
  OPTIGRID_IA_CLAVE      clave de API (nunca se sube a GitHub: .env está en .gitignore)
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

from prompts_ia import SISTEMA, construir_mensaje

PROVEEDORES = {
    "groq": {"url": "https://api.groq.com/openai/v1", "modelo": "llama-3.3-70b-versatile"},
    "openrouter": {"url": "https://openrouter.ai/api/v1", "modelo": "meta-llama/llama-3.3-70b-instruct:free"},
}
TIPOS = ("capacidad", "demanda", "contratos", "carbono", "emisiones", "combinado")
TIEMPO_MAXIMO = 90          # segundos por llamada
TOKENS_RESPUESTA = 4000     # incluye el razonamiento interno de los modelos que «piensan»
TOKENS_REINTENTO = 8000


def _carpetas_config():
    # junto al .exe (PyInstaller) o junto a este archivo
    if getattr(sys, "frozen", False):
        yield Path(sys.executable).resolve().parent
    yield Path(__file__).resolve().parent


def leer_env(archivo):
    """Lee un archivo .env sencillo: CLAVE=valor, con # para comentarios y comillas opcionales."""
    valores = {}
    try:
        lineas = Path(archivo).read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return valores
    for linea in lineas:
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        nombre, valor = linea.split("=", 1)
        nombre = nombre.strip().removeprefix("export ").strip()
        valor = valor.strip()
        if len(valor) >= 2 and valor[0] == valor[-1] and valor[0] in "\"'":
            valor = valor[1:-1]
        elif " #" in valor:
            valor = valor.split(" #", 1)[0].strip()  # comentario al final de la línea
        valores[nombre] = valor
    return valores


VARIABLES = {"proveedor": "OPTIGRID_IA_PROVEEDOR", "url": "OPTIGRID_IA_URL",
             "modelo": "OPTIGRID_IA_MODELO", "clave": "OPTIGRID_IA_CLAVE"}


def configuracion():
    env = {}
    for carpeta in _carpetas_config():
        if (carpeta / ".env").is_file():
            env = leer_env(carpeta / ".env")
            break
    env.update({k: v for k, v in os.environ.items() if k in VARIABLES.values() and v})  # el sistema manda
    cfg = {campo: env.get(var, "").strip() for campo, var in VARIABLES.items()}
    base = PROVEEDORES.get((cfg["proveedor"] or "groq").lower(), PROVEEDORES["groq"])
    cfg["proveedor"] = cfg["proveedor"] or "groq"
    cfg["url"] = (cfg["url"] or base["url"]).rstrip("/")
    cfg["modelo"] = cfg["modelo"] or base["modelo"]
    if cfg["clave"].startswith("PEGA_AQUI") or cfg["clave"].startswith("tu-clave"):
        cfg["clave"] = ""  # plantilla sin completar
    return cfg


def estado():
    cfg = configuracion()
    host = re.sub(r"^https?://", "", cfg["url"]).split("/")[0]
    return {"configurada": bool(cfg.get("clave")), "modelo": cfg["modelo"], "servicio": host}


# ---------------------------------------------------------------- prompt
# El system prompt y el mensaje de cada consulta viven en prompts_ia.py.

EJERCICIO = {  # datos del ejercicio base, para contarle a la IA qué cambió el usuario
    "demand": [1200, 1800, 2000],
    "costs": [[110, 85, 60], [45, 45, 0], [50, 50, 50], [75, 75, 75]],
    "caps": [[5000, 5000, 5000], [600, 1000, 0], [500, 500, 500], [800, 800, 800]],
    "emissions": [500, 0, 0, 250],
    "emission_limit": 1200,
    "renewable_min": 1500,
}



def hechos(datos, solucion):
    """Resumen compacto de lo que calculó el optimizador; es lo único que ve la IA."""
    fuentes = ["Red tradicional", "Solar", "Eólica", "Gas"]
    bloques = ["pico", "medio", "valle"]
    a = solucion.get("analysis") or {}
    margen = solucion["emission_margin"]
    excedente = solucion["renewable_mwh"] - datos["renewable_min"]
    cambios = []
    for clave, nombre in (("demand", "demanda (MWh)"), ("costs", "costo (USD/MWh)"), ("caps", "capacidad (MWh)")):
        for i, (antes, ahora) in enumerate(zip(EJERCICIO[clave], datos[clave])):
            if clave == "demand":
                if abs(antes - ahora) > 1e-9:
                    cambios.append({"parametro": f"{nombre} en {bloques[i]}", "ejercicio": antes, "actual": ahora})
                continue
            for t, (x, y) in enumerate(zip(antes, ahora)):
                if abs(x - y) > 1e-9:
                    cambios.append({"parametro": f"{nombre} de {fuentes[i]} en {bloques[t]}", "ejercicio": x, "actual": y})
    for e, (x, y) in enumerate(zip(EJERCICIO["emissions"], datos["emissions"])):
        if abs(x - y) > 1e-9:
            cambios.append({"parametro": f"emisión de {fuentes[e]} (kg CO2/MWh)", "ejercicio": x, "actual": y})
    for clave, nombre in (("emission_limit", "límite de emisiones (t)"), ("renewable_min", "mínimo renovable (MWh)")):
        if abs(EJERCICIO[clave] - datos[clave]) > 1e-9:
            cambios.append({"parametro": nombre, "ejercicio": EJERCICIO[clave], "actual": datos[clave]})
    return {
        "parametros": {
            "demanda_mwh": dict(zip(bloques, datos["demand"])),
            "costo_usd_mwh": {f: dict(zip(bloques, c)) for f, c in zip(fuentes, datos["costs"])},
            "capacidad_mwh": {f: dict(zip(bloques, c)) for f, c in zip(fuentes, datos["caps"])},
            "emision_kg_mwh": dict(zip(fuentes, datos["emissions"])),
            "limite_emisiones_t": datos["emission_limit"],
            "minimo_renovable_mwh": datos["renewable_min"],
        },
        "solucion": {
            "costo_total_usd_mes": round(solucion["total_cost"]),
            "costo_sin_optimizar_usd_mes": 422500,
            "ahorro_usd_mes": round(solucion["saving_usd"]),
            "emisiones_t": round(solucion["emissions_tons"], 1),
            "renovable_pct": round(solucion["renewable_pct"], 1),
            "mwh_por_fuente_y_bloque": {f: dict(zip(bloques, [round(v) for v in fila]))
                                        for f, fila in zip(fuentes, solucion["matrix"])},
            "precio_marginal_usd_mwh": dict(zip(bloques, [round(v, 2) for v in solucion["marginal_price"]])),
            "costo_bloque_usd": dict(zip(bloques, [round(v) for v in solucion["block_costs"]])),
        },
        "restricciones": {
            "limite_t": datos["emission_limit"],
            "emisiones_margen_t": round(margen, 1),
            "emisiones_al_tope": 0 <= margen < 0.5,
            "emisiones_incumple": margen < -0.5,
            "renovable_excedente_mwh": round(excedente),
            "cuota_renovable_al_tope": datos["renewable_min"] > 0 and excedente < 0.5,
        },
        "cambios_vs_ejercicio": cambios,
        "explicacion_del_motor": a.get("summary", []),
        "alternativas_simuladas": [
            {"id": f"A{i + 1}", "tipo": r["type"], "titulo": r["title"], "ahorro_usd_mes": round(r["saving"]),
             "ahorro_usd_anio": round(r["saving"] * 12), "cambio_emisiones_t": round(r["co2"], 1),
             "detalle": r["text"]}
            for i, r in enumerate(a.get("recommendations", []))
        ],
    }


# ---------------------------------------------------------------- verificación

_NUM = r"\d{1,3}(?:[.,   ]\d{3})+|\d+"
_MONTO = re.compile(
    rf"(?:US\$|\$|USD)\s?(?P<a>{_NUM})(?:[.,]\d{{1,2}}(?!\d))?"          # $12.000  USD 12 000
    rf"|(?P<b>{_NUM})(?:[.,]\d{{1,2}}(?!\d))?\s?(?:USD|US\$|dólares)",   # 12 000 USD  12.000 dólares
    re.IGNORECASE)


def _montos_en_texto(texto):
    """Montos en dólares, con separador de miles punto, coma o espacio, y la moneda antes o después."""
    return [int(re.sub(r"\D", "", m.group("a") or m.group("b"))) for m in _MONTO.finditer(texto)]


def _numeros_permitidos(obj, salida=None):
    salida = set() if salida is None else salida
    if isinstance(obj, dict):
        for v in obj.values():
            _numeros_permitidos(v, salida)
    elif isinstance(obj, list):
        for v in obj:
            _numeros_permitidos(v, salida)
    elif isinstance(obj, (int, float)) and not isinstance(obj, bool):
        salida.update({round(obj), round(abs(obj))})
    elif isinstance(obj, str):
        salida.update(_montos_en_texto(obj))
        salida.update(int(n.replace(".", "")) for n in re.findall(r"\d{1,3}(?:\.\d{3})+|\d+", obj))
    return salida


def _sin_ids(texto):
    """Quita referencias internas como (A2) o «A7» que el modelo a veces copia al texto."""
    return re.sub(r"\s*\((?:id\s*)?A\d{1,2}\)", "", texto).strip()


def verificar(texto, permitidos):
    return all(any(abs(m - p) <= 1 for p in permitidos) for m in _montos_en_texto(texto))


# ---------------------------------------------------------------- llamada

class ErrorIA(Exception):
    pass


def _llamar(cfg, mensajes, max_tokens=TOKENS_RESPUESTA, extras=True):
    """Devuelve (contenido, finish_reason). Los modelos de razonamiento gastan tokens «pensando»
    antes de responder, y esos tokens cuentan en max_tokens: por eso el margen es amplio."""
    cuerpo = {"model": cfg["modelo"], "messages": mensajes, "temperature": 0.2, "max_tokens": max_tokens}
    if extras:
        cuerpo["response_format"] = {"type": "json_object"}
        if "openrouter.ai" in cfg["url"]:
            # pide razonar poco; OpenRouter lo ignora en modelos sin razonamiento
            cuerpo["reasoning"] = {"effort": "low", "exclude": True}
    req = urllib.request.Request(
        cfg["url"] + "/chat/completions", data=json.dumps(cuerpo).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {cfg['clave']}",
                 "X-Title": "OPTIGRID-AI"})
    try:
        with urllib.request.urlopen(req, timeout=TIEMPO_MAXIMO) as resp:
            datos = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detalle = exc.read().decode("utf-8", "replace")[:300]
        if exc.code == 400 and extras:
            # algunos modelos o servicios no aceptan response_format o reasoning
            return _llamar(cfg, mensajes, max_tokens, extras=False)
        if exc.code in (401, 403):
            raise ErrorIA("El servicio de IA rechazó la clave. Revisa OPTIGRID_IA_CLAVE.") from exc
        if exc.code == 404:
            raise ErrorIA(f"El servicio no reconoce el modelo «{cfg['modelo']}». Revisa OPTIGRID_IA_MODELO.") from exc
        if exc.code == 429:
            raise ErrorIA("Se alcanzó el límite de uso del servicio de IA. Espera un momento y vuelve a intentar.") from exc
        raise ErrorIA(f"El servicio de IA respondió con error {exc.code}: {detalle}") from exc
    except TimeoutError as exc:
        raise ErrorIA(f"El servicio de IA tardó más de {TIEMPO_MAXIMO} segundos en responder.") from exc
    except (urllib.error.URLError, OSError) as exc:
        raise ErrorIA("No hay conexión con el servicio de IA.") from exc
    try:
        eleccion = datos["choices"][0]
        return eleccion["message"].get("content") or "", eleccion.get("finish_reason")
    except (KeyError, IndexError, TypeError, AttributeError) as exc:
        detalle = datos.get("error", {}).get("message") if isinstance(datos, dict) else None
        raise ErrorIA(f"El servicio de IA devolvió una respuesta inesperada{': ' + detalle if detalle else '.'}") from exc


def _extraer_json(texto):
    """Devuelve el objeto JSON de la respuesta, o None si no hay uno completo."""
    texto = re.sub(r"^```(?:json)?|```$", "", (texto or "").strip(), flags=re.M).strip()
    inicio, fin = texto.find("{"), texto.rfind("}")
    if inicio < 0 or fin < 0:
        return None
    try:
        obj = json.loads(texto[inicio:fin + 1])
    except ValueError:
        return None
    return obj if isinstance(obj, dict) else None


def recomendar(datos, solucion):
    """Devuelve {"ok", "modelo", "servicio", "resumen", "recomendaciones"} o lanza ErrorIA."""
    cfg = configuracion()
    if not cfg.get("clave"):
        raise ErrorIA("La IA en la nube no está configurada. Copia .env.example como .env y escribe tu clave en OPTIGRID_IA_CLAVE.")
    h = hechos(datos, solucion)
    mensajes = [{"role": "system", "content": SISTEMA},
                {"role": "user", "content": construir_mensaje(h)}]
    resp, motivo = None, None
    for tokens in (TOKENS_RESPUESTA, TOKENS_REINTENTO):  # un reintento con más margen
        contenido, motivo = _llamar(cfg, mensajes, tokens)
        resp = _extraer_json(contenido)
        if resp is not None:
            break
    if resp is None:
        if motivo == "length":
            raise ErrorIA("La respuesta de la IA llegó cortada porque el modelo agotó su límite de tokens, "
                          "incluso al reintentar. Prueba de nuevo o usa un modelo sin razonamiento.")
        raise ErrorIA("La IA respondió, pero no en el formato JSON esperado, incluso al reintentar.")

    locales = {r["id"]: r for r in h["alternativas_simuladas"]}
    permitidos = _numeros_permitidos(h)
    recs, usados = [], set()
    for r in (resp.get("recomendaciones") or [])[:5]:
        ident = str(r.get("id", "")).strip().upper()
        if ident not in locales or ident in usados:
            continue  # la IA solo puede hablar de alternativas que el optimizador simuló, una vez cada una
        base = locales[ident]
        tipo = base["tipo"]
        if tipo not in TIPOS:
            continue
        titulo, texto = _sin_ids(str(r.get("titulo", ""))), _sin_ids(str(r.get("texto", "")))
        if not titulo or not texto:
            continue
        usados.add(ident)
        recs.append({"type": tipo, "title": titulo, "text": texto,
                     "saving": base["ahorro_usd_mes"], "co2": base["cambio_emisiones_t"],
                     "verified": verificar(titulo + " " + texto, permitidos)})
    if not recs:
        raise ErrorIA("La IA no devolvió recomendaciones utilizables.")
    resumen = _sin_ids(str(resp.get("resumen", "")))
    return {"ok": True, "modelo": cfg["modelo"], "servicio": estado()["servicio"], "resumen": resumen,
            "resumen_verificado": verificar(resumen, permitidos), "recomendaciones": recs}
