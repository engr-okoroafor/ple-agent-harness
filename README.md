# ple-agent-harness

An agent harness for Kaggle's **Google - Agent Harness on Physical-Engineering's Last Exam (PLE)**.
It drives a Google-sponsored model (default `google-cloud/claude-opus-5-5`) through long engineering
tasks over the competition's WebSocket protocol, with an engineering-specific workflow:

**survey → plan → draft-early work → completion guard → independent check → fix → validated final message**

![architecture](docs/figures/fig1_architecture.png)

## How it works

| Phase | What happens | Why (dev-set evidence) |
|---|---|---|
| 0. Setup (no model) | Uploads `ple_toolkit/` into the task container, connects MCP apps, surveys the task folders (file tree, superseded-looking files, available libraries/CLIs), extracts deliverable paths from the instruction | Saves the first 5-15 exploratory turns; flags superseded/draft documents up front |
| 1. Planner (read-only, ≤8 % of time, ≤25 min) | Deliverables + schemas, governing vs superseded documents, inputs with sources, method, checks, risks; declares deliverables | Wrong-document and wrong-schema errors are cheaper to prevent than to fix |
| 2. Worker | One tool loop; scripts per deliverable; unit-safe math; `note()` store that survives context resets | — |
| Draft-early checkpoint | At 30 % of the time, any tracked deliverable still missing triggers "write a complete v1 now" | Baseline lost 2/29 dev tasks (score 0) by ending with no deliverable on disk |
| Completion guard | Before the worker may stop, every deliverable is validated in the container (exists, opens, zip members, docx/xlsx/IFC/PDF structure, formula cells without cached values, placeholders); problems are sent back (≤3 times) | Turns "announced it, never wrote it" and broken-office-file failures into fixable feedback |
| 3. Verifier (fresh context, read-only) | Independent checking engineer recomputes key numbers from source documents, checks editions, schema, cross-file consistency, MCP actions; PASS or defect list → ≤2 fix rounds | A fresh context does not inherit the worker's anchoring |
| 4. Final message | Worker summary + automatic deliverable status list | Rubric judges read `final_message` alongside the files |

### `ple_toolkit` (runs inside the task container; Python ≥3.8, standard library only)

- `units` – dimensional analysis (`Q(2.5, "kip/ft").to("kN/m")`, raises on mixed dimensions; SI + US customary,
  kcmil, psf/ksi, ton_ref, gpm/cfm, offset temperatures handled explicitly)
- `electrical` – 3-phase power/current, IEEE/NEC voltage drop, NEC temperature/adjustment derating, conductor R(T),
  transformer FLA/fault current, PF correction, AC impedance, DC modified-nodal analysis with KCL residuals
- `structural` – beam cases, sections, Euler buckling, ASCE 7 Kz/qz, seismic Cs with limits, LRFD combinations,
  diaphragm unit shear/chord force, consolidation settlement (NC/OC), footing pressure, Boussinesq
- `thermo` – conduction, LMTD, ε-NTU, `500·gpm·ΔT`, `1.08·cfm·ΔT`, Darcy–Weisbach/Swamee–Jain, pump power, COP, kW/ton
- `controls` – 2nd-order metrics, Routh–Hurwitz (incl. zero rows), unity-feedback polynomials, RK4 step response
- `econ` – P/A, CRF, escalating series, NPV, IRR, life-cycle cost, payback
- CLIs: `docs` (pdf/docx/xlsx-with-formulas/dxf/ifc/eml/zip → text, library or stdlib fallback),
  `inventory` (folder + tooling survey), `validate` (deliverable checks)

## Configuration (all optional, set under `env:` in `submission.yaml`)

`PLAN` (1), `VERIFY` (1), `MAX_FIX_ROUNDS` (2), `PLAN_SHARE` (0.08), `PLAN_MAX_SEC` (1500), `CHECK_SHARE` (0.22),
`DRAFT_SHARE` (0.30), `COMPACT_AT_TOKENS` (160000), `MAX_OUTPUT_TOKENS` (32000), `REASONING_EFFORT`
(max for Claude/GLM, else high), `VISION` (on for Claude/Gemini/Gemma 4/Llama 4), `MAX_TURNS` / `TOKEN_BUDGET`
(0 = unlimited; used for the score-vs-compute curve). No secrets: the evaluator injects the model endpoint and key.

## Tests

```bash
uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python \
  openai==3.26.1 websockets==15.0.1 pytest python-docx openpyxl ezdxf pypdf reportlab
.venv/bin/python -m pytest tests -q
```

The suite covers the toolkit against textbook answers (electrical, structural, geotechnical, thermal-fluid,
controls, economics, dimensional analysis), document extraction and deliverable validation (including bare-container
fallbacks), deliverable detection, and end-to-end runs over the real WebSocket protocol against a local task
container, a scripted OpenAI-compatible model server, and an MCP app: plan → guard → verify → fix, MCP actions,
image viewing, 429 retry, no retry on 400, context-full recovery, compaction, turn budgets, short time limits,
`cancel` → `done` within the 10 s window, and `serve.py` as a subprocess (the kit's listen + smoke stages).

## Reproduce a submission

From a clone of [`google-research/ple`](https://github.com/google-research/ple) next to this repository
(requires Docker, uv, Harbor 0.20.0, an HF token for the gated dev set, and the local model proxy):

```bash
uv run python -m kit check ../ple-agent-harness --cancel-test
uv run python eval/run.py ../ple-agent-harness          # writes ../ple-agent-harness/artifacts/
uv run python -m kit artifacts ../ple-agent-harness
git -C ../ple-agent-harness add -A && git -C ../ple-agent-harness commit -m "harness + dev artifacts"
```

`taskbridge.py` is the organizers' unmodified protocol module (Apache-2.0, Google LLC).

## License

Apache-2.0 (see `LICENSE`).
