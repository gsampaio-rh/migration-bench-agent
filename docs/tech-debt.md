# Checklist — residual agent + Amazon debt

Fonte única (unifica o antigo tech-debt §1–§9 e o BACKLOG 1–30).  
Amazon / `final_eval` **nunca** no loop do agent.

**Legenda:** `[x]` done · `[~]` in progress · `[ ]` open · `[–]` out / later · `[!]` keep-off

**Release atual:** **v1.1.8** (`pyproject.toml` / `CHANGELOG.md`) — compile-steer + java-compile escalate grace.  
**Best Amazon (optional compare):** `runs/20260804T224654Z-v1.1.2-devstral-floors15` = **10/15** Docker.  
**Last full gate (primary compare):** `runs/20260805T121600Z-v1.1.4-devstral-floors15-gate` = **8/15** Docker.  
**Latest remasure:** `runs/20260805T174735Z-v1.1.8-devstral-floors15-gate` = **9/15** Docker (flat vs v1.1.6: +cloudiator −oauth2).  
**Prior gate:** `runs/20260805T153200Z-v1.1.6-devstral-floors15-gate` = **9/15**; `…-v1.1.4-…` = **8/15**.  
**Canary:** `…-v1.1.8-devstral-cloudiator-canary` Amazon maximal Docker **1/1** (confirmed on n=15).  
**Scoreboard:** Amazon maximal `Success` only; `agent_status` = harness stop telemetry. Board: `compare-all-runs.html`.

---

## IN PROGRESS (agora)

- [x] **Quality gate `num_tests > 0`** — `mvn_verify` fails on exit 0 with zero Surefire cases (`ZERO_TESTS_DISCOVERED` + assertive fail-continue). Auto junit-vintage / JUnit4→5 still backlog (agent acts on gate feedback).
- [x] **p3-full-run / gate remeasure** — agent batch + Amazon maximal Docker eval done on `…-floors15-gate` (**8/15**). Did not beat proof 10/15.
- [x] **`aggressive_compact` role-safe** — v1.1.5: slice aligns to `assistant`↔`tool` pairs; slim QG tails in compact sticky. Was killing arteam/conversation-kit with HTTP 400.
- [x] **Surefire multi-module discovery** — v1.1.5: `**/target/surefire-reports/TEST-*.xml` (false ZERO_TESTS on light-calendar / thrash on arteam+conversation-kit).
- [x] **POM `edit_file` safety** — v1.1.5: reject non-well-formed / duplicate project-level identity tags before write (cloudiator-class damage).
- [x] **v1.1.6 pipeline floors + yield floor gate + disconnect retry** — observe re-applies floors; `blocking_facts` gap lines; live `dependency_floors` on yield; `RemoteDisconnected` retries.
- [x] **v1.1.6 full gate remasure** — Amazon **9/15** Docker; metrics + `report.html` vs v1.1.4 (8/15) / v1.1.2 (10/15); `compare-all-runs.html` regenerated. Flip: arteam F→T vs 1.1.4; cloudiator T→F vs 1.1.2.
- [ ] **Hard fails (6 Amazon False on v1.1.6)** — build/verify real, não “Tests run: 0”:

  | Instance | Bloqueio | Próximo ataque |
  |---|---|---|
  | `cloudiator__visor` | Guava `IperfSensor` / POM thrash | **Recovered on n=15** (grace+steer; Amazon True) |
  | `BjoernKW__oauth2-with-jira` | Spring Security OAuth API | **Lost on n=15** vs 1.1.6 — wrong `AuthenticationMethod` vs `ClientAuthenticationMethod.CLIENT_SECRET_BASIC` |
  | `dhutchison__sonar-alloweddependencies-plugin` | `sonar-plugin-api:9.9…` fora do Central | pin floor Central / repo SonarSource |
  | `orctom__laputa` | rewrite fail + Surefire/Jacoco fork crash | plugin floors (jacoco/surefire) + SLF4J + reactor |
  | `mjeanroy__springmvc-mustache` | jakarta/javax inconsistente + JSP missing | Spring 6 / jakarta.servlet.jsp + reactor |
  | `zalando__opentracing-toolbox` | Boot 2.7 + compile proxy | forçar Boot 3 / repair compile |
  | `camunda-community-hub__camunda-bpm-junit5` | testes H2/deployment pós-bump | agent test-repair ou soft-floor H2 |

---

## Shipped in v1.1.2

- [x] **Remeasure Devstral floors15** — first Amazon **4/15** (vs catchup 6); first 0/15 was bogus (`ModuleNotFoundError: git` sem `.venv`).
- [x] **Uplift ≥10/15** — initiative `amazon-uplift-10-of-15` HIT **10/15**.  
  Path: timeout/retry → eval `.venv` → recover LOST → cross-POM `${prop}` floors + `slf4j-simple` → JUnit discovery hand-fixes (oauth2, light-calendar). Soft floors / KB deferred.
- [x] **LLM timeout → `provider_timeout`** — timeout/retry + `result.json` status (não mais silent `unknown`).
- [x] **Eval `.venv` pin** — `scripts/run-external-eval.sh` prefer `$ROOT/.venv/bin/python`.
- [x] **Messages Option B** — LLM copy em `migbench_agent.messages`; policy/harness delegate.
- [x] **Experiment report D3 streak board** — `generate_experiment_report.py` (+ compare Devstral vs Claude).
- [x] **Proof run renamed** — `…-v1.1.1-devstral-floors15` → `…-v1.1.2-devstral-floors15` (+ metrics/report/compare regenerados).

---

## A. Amazon failure debt (pipeline + eval wrapper)

Código das Fases 1–4 **shipped**; Amazon proof **10/15** no floors15.

- [x] **§6 Dep floors** — vendored `dependency_floors.json` + `apply_dependency_floors` pós-rewrite  
- [x] **§7 Reactor sibling** — post-rewrite hygiene (`mvn install -DskipTests` multi-module) + `reactor_hygiene`  
- [x] **§8 Mixed majors** — wipe `**/target` pós-rewrite + pré-characterize workspace  
- [x] **Residuals** — observer `dep_version_gap` / `reactor_sibling_resolve` → `must_clear`  
- [x] **§9 Eval wrapper** — `write-eval-reports.py` structured `failure_reasons` (dep gap / sibling / majors); Docker `/data/migrated_repo` → instance_id via GitHub URL  
- [x] **Re-measure Amazon** — floors15 proof = **10/15** (meta ≥10); gate remeasure v1.1.4 Docker = **8/15** (não bateu proof)
- [~] **Phase 5 `light-calendar` / JUnit discovery** — win Amazon via hand-fix (`junit-vintage-engine`); automação ainda aberta (ver IN PROGRESS quality gate)
- [ ] Sticky HS opcional para assinatura sibling-SNAPSHOT (agent)
- [ ] **Floors → test break (estrutural)** — ver nota abaixo; residual vira Surefire, agent escala em `workspace_tests`
- [ ] **Floor migration knowledge base (futuro)** — ver nota abaixo; mapa GAV → recipe OpenRewrite / soft-floor / agent; não snowflake ad hoc

### Nota: floors → test break

O bump determinístico de deps (h2 1.4→2.x, poi 3→5, etc.) corre **sem** ajustar testes/código da app. Efeito típico no characterize/handover:

- menos `java17_bytecode` / dep-gap (pipeline “mais certo” em versões)
- **mais** `workspace_tests` error tasks (Surefire vermelho por incompat API/comportamento)

O agent então gasta o loop em falhas de teste; com `escalate_after_consecutive_failed_quality_gates=3` sai `escalated` **antes** de bater `max_turns`. Não é janela de timeout curta — é residual mais difícil + estratégia fraca em testes. Mitigações: floors condicionais / allowlist; pós-bump smoke; residual/handover com `dependency_bumps` em `blocking_facts` (**shipped**); agent better at test repair (#19 diagnose `mvn test` vs gate verify); só então mexer em `escalate_after`.

Evidência pós-10/15: **camunda** (H2 SQL / deployment) é o caso clássico desta classe.

### Nota: floor migration knowledge base (futuro)

Automação por GAV só vale se for **conhecimento acumulado e reutilizável**, não case-by-case do corpus 15. Ideia: KB (doc ou tabela ao lado de `dependency_floors.json`) que, por floor GAV, registra:

| Classe | Ação | Exemplos (seed) |
|---|---|---|
| Recipe upstream estável | pipeline OpenRewrite (API+dep), floor Python só safety-net | POI → `UpgradeApachePoi_5`; Mockito → `Mockito1to5Migration` |
| Bump POM-only / sem recipe útil | soft-floor, residual `dep_version_gap`, ou agent | H2 1.4→2.x; slf4j major |
| Já coberto por outra recipe | não floor duplicado | `spring-*` se Boot chain rodou |

Regra: **não** inventar recipe case-by-case só pro nosso 15; só adotar o que OpenRewrite (ou nós) mantém e validar com remeasure. Evidência floors15: POI/Mockito recipes teriam ROI marginal neste n=15; H2 sem recipe continua o buraco (camunda). Crescer a KB quando um GAV se repetir em falhas Amazon / `workspace_tests` pós-floor.

---

## B. Catch-up combo IN (HS + Gate L2 + F1) — shipped

Knob histórico `devstral_catchup_hs_gate_f1` (baseline Amazon **6/15** pré-floors).

- [x] **#1** Tool-output hygiene / Maven `error_signature`  
- [x] **#2** Surefire/JUnit failure digest  
- [x] **#3** Sticky failure signature (clear/compact)  
- [x] **#9** Gate L2: majors exclusivos `{61}`  
- [x] **#10** Pass alinhado a build limpo (`mvn_verify`) — sem Amazon no loop  
- [x] **#11** Fail-continue UX  
- [x] **#12** Ladder F1: warn → force yield → escalate  
- [x] Messages Option B — LLM copy em `migbench_agent.messages`

---

## C. Agent hygiene (tech-debt §1–§5)

Não move Amazon sozinho; útil em paralelo com hard-fails / quality gate.

- [x] **§1** Reescrever jargon em `messages/prompts.py` → yield/quality-gate
- [x] **§2** Extrair `harness.py` → `hooks/` por momento (`post_tool` / `on_tool_streak` / `on_yield`); loop magro no harness
- [x] **§3** Separar `artifacts/state.py` — `dirs.py` (mkdir) + `task_state.py` (≠ pipeline `residual_graph`)
- [x] **§4** Split `artifacts/trace.py` → `observability/` (`events` / `console` / `llm_turns` / `token_totals` + `AgentTrace` facade)
- [x] **§5** Split knobs vs assemble (wording em `messages/`)  
  Knobs → `migbench_agent/config.py`; assemble → `migbench_agent/context/`
  (`prepare` / `clear` / `sticky` / `compact`; hygiene, not a hook).
  Rules-vs-apply deferred.
- [x] **Code/trace rename** — `stop_eval` → `quality_gate` (API, sticky JSON, budget knob, `trace.jsonl` event); legacy budget key dropped
- [x] **LLM timeout → `provider_timeout`** — shipped v1.1.2 (`request_timeout` + retries + status no harness)
- [x] **Eval precisa do `.venv` (GitPython)** — shipped v1.1.2 (`run-external-eval.sh` prefer `.venv`)
- [x] **Post-hygiene layout** — `policy/` = yield completion only; `tools/goal_checks` + named check tools; `budget.py` at package root; docs in `docs/agent-architecture.md`
- [x] **Break `tools ↔ policy` import cycle** — suite I/O in `tools.goal_checks`; `policy → tools` only (no ports/harness wiring)

---

## D. Backlog Tier A OUT (depois da combo)

- [–] **#4** Clear-with-summary (anti `[cleared tool_result]` cego)  
- [–] **#5** Cortar full handover JSON do turn 1  
- [–] **#6** Compact que preserva failures (pin high-signal)  
- [–] **#7** Tail inteligente ERROR (não last-N cego)  
- [–] **#8** Dedup de shell idêntico  

---

## E. Backlog Tier B — policies / loop (13–20)

- [ ] **#13** Ladder F2: repetição warn → force yield → escalate  
- [ ] **#14** Soft verify após K edits  
- [ ] **#15** Sensor de progresso (signature/tasks flat)  
- [ ] **#16** Budget dual + visibility no sticky  
- [ ] **#17** Escalation / `result.json` rico (`escalation_cause`)  
- [ ] **#18** Zero-edit pass auditável  
- [ ] **#19** Separar diagnóstico `mvn test` vs gate `mvn clean verify`  
- [ ] **#20** `inspect_pom` rico + windowed `read_file`  

---

## F. Método / experimentos (Tier C 21–26)

- [x] **#21 / report** — metrics + HTML report + D3 streak board / compare (v1.1.2); strata/patologia ainda abertos abaixo  
- [ ] **#22** Dashboard strata TP/FP/BE + token share  
- [ ] **#23** Calibração como gate de release do harness  
- [ ] **#24** Ablation protocol DR6 (um knob por run)  
- [ ] **#25** Experimento isolado: gate L2 only  
- [ ] **#26** Experimento isolado: CE hygiene (1–8)  

---

## G. KEEP-OFF (Tier D)

- [!] **#27** F5 forte: verify após cada edit — só se #14 falhar  
- [!] **#28** Multi-agent topology  
- [!] **#29** Reflexion unbounded  
- [!] **#30** Prompt-only “não declare vitória” como primário  

---

## Invariantes

1. Sem `final_eval` / MigrationBench / Amazon judge no agent.  
2. Amazon só via `scripts/run-external-eval.sh`.  
3. Não mudar copy/knobs mid-batch de um run ativo.  
4. Detalhe longo das ablations / drafts de copy: ver git history deste arquivo e `docs/experiments/migbench-agent-compare/` se precisar.

---

## Próximo passo

1. Atacar hard fails na ordem ROI: **sonar** → **laputa** → **mustache** → **zalando** → **camunda** (repo-specific; not general harness).  
2. Soft-floors / KB H2 (future).  
3. Optional: auto junit-vintage se o agente não recuperar discovery via gate feedback.  
Hygiene + `num_tests>0` gate + prompt rewrite shipped; full floors15 remeasure closes the gate initiative.
