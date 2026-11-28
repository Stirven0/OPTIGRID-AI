# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

OPTIGRID-AI: a university Operations Research (IO = Investigación de Operaciones) project. It solves a linear program for the cheapest energy supply mix across 4 sources and 3 demand blocks, under an emissions cap and a renewable-energy minimum. It ships as a local web app packaged as a Windows `.exe`. All user-facing text (UI, errors, docs) is in Spanish. Keep it that way.

This folder is its own git repo (remote `git@github.com:Stirven0/OPTIGRID-AI.git`, branch `main`), nested inside a git repo of the user's whole home directory (`C:/Users/julio`); run git commands from here, never from the home repo. Commit or push only when the user asks.

**Secrets.** The AI key lives in `OPTIGRID-AI-paquete/.env` and in `informe/clave_ia.tex`. The compiled report PDF and the Overleaf zip embed it, because the professor's copy includes a test key. All four are in `.gitignore`. Never print the key, never stage those files, and before any push run `git grep --cached` for a fragment of the key.

## Layout

- `OPTIGRID-AI-paquete/`: the source package. All code lives here.
  - `web_app.py`: the whole backend: the PuLP model plus a stdlib `http.server` server.
  - `web/`: the frontend: `index.html` (markup), `styles.css` and `app.js`. There is no build step and it works offline.
  - `resultados/`: saved outputs (the supply matrix CSV and the cost/emissions chart PNG). Nothing in the code writes these.
  - `crear_exe.bat`: the PyInstaller build.
- `OptiGrid-AI · Dashboard.html` (root): a separate static dashboard that never calls the backend.
- `informe/`: the improvement report for the course, written in LaTeX (`informe_optigrid_mejoras.tex` plus `figuras/`). MiKTeX is installed per-user. To compile, run `& "$env:LOCALAPPDATA\Programs\MiKTeX\miktex\bin\x64\pdflatex.exe" -interaction=nonstopmode informe_optigrid_mejoras.tex` twice from `informe/` (the second pass fills in the table of contents). `informe_optigrid_overleaf.zip` bundles the source for Overleaf.
  - `clave_ia.tex` is optional and generated from `.env`. When present, it defines `\claveIA`, and Annex B prints the key for the professor. When absent, the report still compiles and shows a notice instead.
- `*.exe`, `.pdf`, `.pptx` (root): built binaries and course deliverables (research paper and slides). Don't edit them.

## Commands

Run these from `OPTIGRID-AI-paquete/`:

```powershell
python -m pip install -r requirements.txt   # pulp, matplotlib
python web_app.py                            # serves http://127.0.0.1:8765 and opens the browser
crear_exe.bat                                # builds dist/OPTIGRID-AI.exe (PyInstaller --onefile --windowed, bundles web/ and pulp's CBC solver)
```

`.claude/launch.json` defines a preview server named `optigrid` on port 8766. It uses that port so it doesn't collide with an `.exe` already running on 8765.

There are no tests and no linter. To check the solver, call the endpoint with the exercise defaults:

```powershell
python -c "import web_app,json; print(json.dumps(web_app.solve({'demand':[1200,1800,2000],'costs':[[110,85,60],[45,45,0],[50,50,50],[75,75,75]],'caps':[[5000,5000,5000],[600,1000,0],[500,500,500],[800,800,800]],'emissions':[500,0,0,250],'emission_limit':1200,'renewable_min':1500}), indent=1))"
```

Expected values: total cost $267,000/month, 3,100 MWh renewable (62%), 850 t CO₂, and savings of $155,500 (36.80%) against the $422,500 baseline.

## Architecture

- **HTTP API.**
  - `GET /` serves `web/index.html`.
  - `GET /<file>` serves loose files from `web/`, but only extensions listed in `STATIC_TYPES` and never subpaths or `..`. A new file type must be added to that whitelist.
  - `GET /health` returns `ok`, and `POST /solve` takes a JSON payload and returns the result JSON. Validation errors come back as HTTP 400 with `{"ok": false, "message": ...}`. An infeasible model comes back as HTTP 200 with `ok: false`.
- **The LP model, `solve()` in `web_app.py`.**
  - Variables: `x[e][t]` is MWh from source `e` (4 sources) in block `t` (3 blocks: pico/medio/valle). `y[t]` is the cost of block `t`.
  - Objective: minimize Σy.
  - Constraints: demand is met exactly in each block, plus the per-source capacities. Emission rates are in kg/MWh, and the cap `emission_limit` is in tonnes, hence the `*1000`.
- **Hardcoded assumptions.**
  - Source order is fixed: 0 = traditional grid, 1 = solar, 2 = wind, 3 = gas cogeneration.
  - Sources 1 and 2 are the ones treated as renewable, `(1, 2)` in the code.
  - The baselines `BASE_COST = 422500` and `BASE_EMISSIONS = 2187.5` are constants, used for the savings and reduction metrics.
  - Changing the number of sources or blocks means updating the dimension checks in `solve()` and the `defaults`/input-ID scheme in `app.js` together.
- **Recommendation engine, `analyze()` in `web_app.py`.**
  - `solve()` = `parse()` (validation) → `optimize()` (the LP; also returns duals: `demand_price`, `emission_price_ton`, `renewable_price`) → `analyze()`.
  - `analyze()` produces the `analysis` field: `summary` (a per-block explanation in Spanish) and `recommendations` (`{type, title, text, saving, co2}`).
  - Every figure comes from re-solving a modified copy of the model (`scenario()`), not from arithmetic on the duals. That is about 20–25 extra CBC solves, ~1 s per request.
  - "Marginal" checks use `eff(e, t)`: the purchase cost plus the shadow costs of CO₂ and the renewable quota. Without that, the analysis breaks whenever the emissions cap or the renewable quota binds.
  - A failure in `analyze()` is caught so that the main solution still renders.
  - The frontend draws the result in `renderAnalysis()`.
- **Cloud AI advisor, `asesor_ia.py`.**
  - `POST /ia/recomendar` re-solves the model, sends a compact JSON of facts (`hechos()`) to an OpenAI-compatible `/chat/completions` endpoint, and asks for JSON back. It uses stdlib `urllib`, so it adds no dependencies.
  - Configuration lives in a `.env` next to the `.exe` or the script, parsed by a small reader in `leer_env()` (no python-dotenv). `.env.example` is the template, and its placeholder `PEGA_AQUI_...` counts as no key. The variables are `OPTIGRID_IA_PROVEEDOR`, `OPTIGRID_IA_URL`, `OPTIGRID_IA_MODELO` and `OPTIGRID_IA_CLAVE`; real environment variables take precedence over the file. The configured service is OpenRouter.
  - The LLM never supplies numbers. Recommendations whose `tipo` was not simulated are dropped, and `saving` and `co2` are copied from the local engine. Any `$` amount in the text that isn't in the facts sets `verified: false`, which the UI shows as "Cifras sin verificar".
  - The prompts live in `prompts_ia.py`. `SISTEMA` is the fixed system prompt: the advisor persona, the reasoning order, the priority criteria, and the number and style rules. `construir_mensaje(h)` builds the per-scenario user message: inputs with changes against `EJERCICIO`, model results, simulated alternatives, a context-dependent "foco" from `_foco()`, and the task. It also includes the raw facts as JSON.
  - Every number in the prompt must come from `hechos()`, otherwise `verificar()` can't check it.
  - Reasoning models spend completion tokens thinking. That's why `TOKENS_RESPUESTA` is 4000, OpenRouter is sent `reasoning: {effort: low}`, and a `finish_reason == "length"` triggers one retry with `TOKENS_REINTENTO`. Responses take 20–40 s.
  - Every failure returns `{ok: false, message}` in Spanish, and the UI keeps showing the local engine's recommendations.
  - The key stays server-side.
  - To test without a key, point `OPTIGRID_IA_URL` at a mock server. `.claude/launch.json` has an `optigrid-ia-simulada` preview on port 8767 that expects a mock on 8799.
- **The frontend's `defaults` object in `app.js`** holds the exercise data. Input element IDs follow `d{t}` (demand), `c{e}{t}` (cost), `k{e}{t}` (capacity) and `e{e}` (emissions). "Restaurar datos del ejercicio" resets the form to `defaults`.
- **Asset paths.** `ROOT` resolves to `sys._MEIPASS` inside the PyInstaller bundle, otherwise to the script's directory. Keep any new asset paths relative to `ROOT` and add them to `--add-data` in `crear_exe.bat`.
- **Binding.** The server binds to `127.0.0.1` only, on purpose.
