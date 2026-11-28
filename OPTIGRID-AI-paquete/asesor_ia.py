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

PROVEEDORES = {
    "groq": {"url": "https://api.groq.com/openai/v1", "modelo": "llama-3.3-70b-versatile"},
    "openrouter": {"url": "https://openrouter.ai/api/v1", "modelo": "meta-llama/llama-3.3-70b-instruct:free"},
}
TIPOS = ("capacidad", "demanda", "contratos", "carbono", "emisiones", "combinado")
TIEMPO_MAXIMO = 45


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

INSTRUCCIONES = """Eres el asesor energético de OPTIGRID-AI. Escribes para el gerente de una planta industrial \
que no sabe programación lineal. Recibes en JSON los parámetros, la solución óptima y las alternativas que el \
optimizador ya simuló, cada una con su ahorro mensual exacto en USD y su cambio de emisiones en t CO2.

Reglas:
1. Usa SOLO cifras que aparezcan en los datos. No calcules, no redondees de otra forma y no inventes montos, \
porcentajes ni plazos de recuperación.
2. Escribe en español claro, en segunda persona ("puedes", "te conviene"), sin jerga.
3. Prioriza: primero lo que más ahorra con menos riesgo. Si una alternativa ahorra dinero pero aumenta las \
emisiones, dilo.
4. Cada recomendación debe corresponder a una alternativa simulada: copia su campo "id" tal cual (A1, A2...) en el campo "id" de la respuesta, pero nunca lo menciones en el texto. No repitas una misma alternativa.
5. Máximo 5 recomendaciones, de 2 a 4 oraciones cada una.

Responde únicamente con un objeto JSON con esta forma:
{"resumen": "2 o 3 oraciones sobre el plan óptimo y su principal oportunidad",
 "recomendaciones": [{"id": "<id de la alternativa, p. ej. A1>", "titulo": "acción concreta en menos de 8 palabras",
                      "texto": "explicación y siguiente paso"}]}"""


def hechos(datos, solucion):
    """Resumen compacto de lo que calculó el optimizador; es lo único que ve la IA."""
    fuentes = ["Red tradicional", "Solar", "Eólica", "Gas"]
    bloques = ["pico", "medio", "valle"]
    a = solucion.get("analysis") or {}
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
        },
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


def _llamar(cfg, mensajes, formato_json=True):
    cuerpo = {"model": cfg["modelo"], "messages": mensajes, "temperature": 0.2, "max_tokens": 1400}
    if formato_json:
        cuerpo["response_format"] = {"type": "json_object"}
    req = urllib.request.Request(
        cfg["url"] + "/chat/completions", data=json.dumps(cuerpo).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {cfg['clave']}",
                 "X-Title": "OPTIGRID-AI"})
    try:
        with urllib.request.urlopen(req, timeout=TIEMPO_MAXIMO) as resp:
            datos = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detalle = exc.read().decode("utf-8", "replace")[:300]
        if exc.code == 400 and formato_json:
            return _llamar(cfg, mensajes, formato_json=False)  # algunos modelos no aceptan response_format
        if exc.code in (401, 403):
            raise ErrorIA("El servicio de IA rechazó la clave. Revisa OPTIGRID_IA_CLAVE.") from exc
        if exc.code == 404:
            raise ErrorIA(f"El servicio no reconoce el modelo «{cfg['modelo']}». Revisa OPTIGRID_IA_MODELO.") from exc
        if exc.code == 429:
            raise ErrorIA("Se alcanzó el límite de uso del servicio de IA. Espera un momento y vuelve a intentar.") from exc
        raise ErrorIA(f"El servicio de IA respondió con error {exc.code}: {detalle}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ErrorIA("No hay conexión con el servicio de IA. Se muestran las recomendaciones del motor local.") from exc
    try:
        return datos["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ErrorIA("El servicio de IA devolvió una respuesta con un formato inesperado.") from exc


def _extraer_json(texto):
    texto = re.sub(r"^```(?:json)?|```$", "", texto.strip(), flags=re.M).strip()
    inicio, fin = texto.find("{"), texto.rfind("}")
    if inicio < 0 or fin < 0:
        raise ErrorIA("La IA no devolvió JSON.")
    return json.loads(texto[inicio:fin + 1])


def recomendar(datos, solucion):
    """Devuelve {"ok", "modelo", "servicio", "resumen", "recomendaciones"} o lanza ErrorIA."""
    cfg = configuracion()
    if not cfg.get("clave"):
        raise ErrorIA("La IA en la nube no está configurada. Copia .env.example como .env y escribe tu clave en OPTIGRID_IA_CLAVE.")
    h = hechos(datos, solucion)
    contenido = _llamar(cfg, [{"role": "system", "content": INSTRUCCIONES},
                              {"role": "user", "content": json.dumps(h, ensure_ascii=False)}])
    try:
        resp = _extraer_json(contenido)
    except ValueError as exc:
        raise ErrorIA("La respuesta de la IA no es JSON válido.") from exc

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
