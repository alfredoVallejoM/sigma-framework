# SIGMA-FINAL — única campaña final de investigación experimental

**Fecha:** 2026-12-12 · **Estado:** PLANIFICADA, no ejecutada.  
**Rama rectora:** r15-local-closure · **Base:** 576d393e44504bc013991bd055974bc46e80c289.  
**Diseño estructurado:** [final-campaign.json](final-campaign.json).  
**Inventario de rescate:** [r15-artifact-inventory.json](r15-artifact-inventory.json).

## 1. Objetivo y decisiones de cierre

Terminar la investigación sobre el potencial, propiedades y límites de la familia Sigma, no construir una plataforma comercial. Este programa es la única cola de trabajo activo; reemplaza la precedencia de los roadmaps anteriores sin borrar sus documentos, código, tags ni datos. No modifica la especificación matemática, los IDs, wires, KATs, corpus ni prerregistros congelados. R0–R14.1 se conservan como ingeniería histórica validada según sus informes (no como auditoría criptográfica). R12.5 es la construcción principal, R12 su ablación, v2.2 un baseline histórico. R15 se recupera íntegro bajo su protocolo; la adquisición complementaria tiene identidad independiente.

Quedan SUSPENDIDOS/FUERA DE ALCANCE BASE, ST0–5, SV0–3, SA0–3, REL0–3, PX0–5, IX0–5, ML0–3, NR0–3, AX0–2. Conservar código y mediciones de ST/SV/SA/PX/IX, pero no exigir sus gates. No continuar CAS, gateway, políticas, registros, SDK, port nativo, ZK, interoperabilidad ni fingerprint molecular; no v4 ni nuevas suites. PARAM-04/05/06 conservan clasificación exploratoria y no imponen hosts físicos al cierre interno. R16 es reproducción/revisión externa posterior, no dependencia del trabajo interno. No activar, restaurar, lanzar ni crear GitHub Actions. No borrar ramas ni mover tags.

Si aparece un defecto, conservar evidencia, aislar alcance, corregir exclusivamente runner/auditor o implementación afectada con regresión. Una modificación matemática exige nueva identidad y decisión explícita, no se autoriza en esta campaña. Un resultado negativo no es un defecto. Ninguna ampliación surge automáticamente de un resultado desfavorable.

## 2. Universo experimental y preguntas

Doce suites hash existentes, extraídas del registro de suites y presets:

| Línea | Perfiles |
|---|---|
| v2.2 | lightweight, reference, simultaneous, paranoid-wide, paranoid-deep, paranoid-deep-vector; RealTime es política incremental |
| R12 | REFERENCE_IAP_V3, DEEP_V3, DEEP_VECTOR_V3 |
| R12.5 | REFERENCE_IAP_HISTORY_V3, DEEP_HISTORY_V3, DEEP_VECTOR_HISTORY_V3 |
| Baselines | SHA-256, SHA-512, SHA3-512, BLAKE2b-512, SHAKE256 con 64 B |
| Controles adicionales | concatenación de cuatro primitivas, SHA-512 iterado domain-separated, controles defectuosos ya congelados |

EXPLICIT_AUDIT_V3 es envelope de evidencia, no séptima suite v3. Psi/v1 históricos con defectos conocidos, no nuevas mediciones. Comparaciones R12/R12.5 pareadas por familia Wide, Deep, DeepVector. No equivaler seguridad por igualar anchura o coste.

| Pregunta | Reutilizar | Complemento | Resultado |
|---|---|---|---|
| Q1 Separación histórica y persistencia de colisiones | HIST-01/02/03/05 | D1 a anchura real, conformidad | Cruces naturales/condicionados, coalescencia, truncamiento |
| Q2 Efecto de la ventana y feedback | RED-02/03/04/05 | ninguno por defecto | Coste/éxito y curvas por n,k; preimagen, segunda preimagen, multiobjetivo |
| Q3 Layout y ramas | HIST-06, LAYOUT-04, BRANCH-05/06, EXP-05/07/14/18 históricos | D1 | Dependencias, difusión, vector vs fold |
| Q4 Parámetros y reutilización de trabajo | PARAM-01/02/03, TMTO-01/02, EXP-17 | B8 | Distribución conjunta, grinding, frontera offline/online/memoria |
| Q5 Anomalías estadísticas | STAT-01, EXP-08 histórico | D1 sin duplicar STAT | Anomalías por construcción/corpus y controles |
| Q6 Coste y utilidad práctica | EXP-01/06/09/10, ST5 histórico | B1–B8 | Rendimiento, memoria, I/O, coste por estado, verificación |

Q1–Q5 estudian construcciones/modelos, Q6 implementación y entorno concreto. Prohibido extrapolar pendientes reducidas a 512 bits, sumar anchuras como bits de seguridad, inferir independencia de ramas o confundir ventanas con prueba de secuencialidad. No claims de producción, contraseñas, side channels, ASIC, VDF, autenticación novedosa; Ed25519 aporta autenticación, no Sigma.

## 3. F0 — rescate inmediato e inventario

Caducidad más temprana observada: **2026-12-20T03:38:24Z**. Inventario remoto: 1.231 artefactos R15, incluidos bundles y duplicados de recuperación, 251.210.893 bytes comprimidos. Los 1.224 shards internos están enumerados, no verificados individualmente. Prioridad absoluta antes de cambiar código.

| Grupo | Run adquisición | Shards listados | RunKeys previstos | Estado observado |
|---|---:|---:|---:|---|
| W1 | 35558201523 | 24/24 | 8.256 | recuperación PASS, run 35599194732, artefacto 10637704680 |
| W2 | 35589380107 | 576/576 | 49.664 | merge falló: receipt RunKey mismatch BRANCH-05/branch-05-000/00000000.json |
| W3A | 35592806736 | 240/240 | 74.240 | merge falló: receipt RunKey mismatch RED-02/red-02-000/00000000.json |
| Amendment | 35599571652 | 384/384 | 11.392 | PASS, artefacto 10660455099 |
| STAT | 35599597682 | 0/512 localizados | 1.536 | preflight mypy falló, adquisición no verificada |
| Total | | 1.224/1.736 | 145.088 | no PASS final |

Descarga de resultados existentes, no ejecución de workflows (gh autenticado y espacio suficiente):

```bash
repo=alfredoVallejoM/sigma-framework
root="$HOME/sigma-final-data"
mkdir -p "$root/recovery"
for run in 35558201523 35599194732 35599188916 35589380107 35592806736 35599571652; do
  gh run download "$run" --repo "$repo" --dir "$root/recovery/$run" || exit 1
done
(cd "$root/recovery" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
(cd "$root/recovery" && sha256sum -c SHA256SUMS)
```

Conservar también ZIP originales por ID con digest GitHub cuando sea accesible. Verificar nombres/IDs contra inventario, contar directorios de shards y manifiestos, no contar archivos como RunKeys. Mantener segunda copia en soporte independiente y verificar hashes. Registrar ubicación y fecha de custodia. La extracción gh no verifica por sí sola el digest del ZIP original. Ningún raw grande en Git. Si caducan, buscar copias locales, registrar IDs irrecuperables y decidir recuperación; no impedir salvar el resto por un archivo ausente. Gate F0: inventario reconciliado y dos copias verificadas o pérdidas explícitas con decisión. El JSON publicado es metadato, no backup.

## 4. F1 — cierre de los 143.552 RunKeys internos R15

No repetir W1 ni Amendment por defecto. Los logs históricos registran W1 8.256/8.256; Amendment 11.392/11.392 (PARAM-02 128 success; RED-04 8.602 success y 2.662 censurados). Revalidar desde originales. El autopilot 35619279454 tuvo success global pero su merge/análisis quedó skipped: no existe PASS final por ese indicador.

Fuentes verificadas: tag sigma-v3-r14-freeze-v1 → 80214afde29b3596af83265e18c1e2926e14dd2f; tag sigma-v3-r15-internal-amendment-v1 → 108f0434a07d85fd6798b1bdb1d306a6cb3293cf. R12.5 5ac306bb23acae0e0a4ef03eb56b3062343c2127; R13 8a71de3d350ea8215c481e16c9eadbeed54066ef. Usar bundles/configs efectivos de los runs, no el campaign-index preliminar del árbol (puede contener cantidades anteriores a R14.1). No mover tags.

### F1.1 Identidad y recuperación selectiva

Validar cada registro contra receipt (SHA-256 de bytes), RunKey canónico (freeze, attack, cell, replicate), ledger de shard, seed derivada, manifiesto, hashes de wheel/config/prerregistro/lock, fuente, fase y terminal status. Comprobar schema estricto, cardinalidad por celda y ausencia de duplicados. Diferenciar hash interno del registro y hash de bytes. Revisar experiments/r15_data.py, r141_schema.py, r15_confirmatory_internal.py y r15_wave{1,2,3a}_dataset.py. Fallo W2/W3A: RunKey mismatch después de comprobar hash del registro; causa no demostrada. Si sólo es codificación legítima demostrable, vista derivada con recibo original, traducción versionada, prueba biyectiva y contraejemplo; nunca editar los recibos para que pasen. Si identidad ambigua, seed incorrecta o semántica distinta, aislar y readquirir únicamente ese RunKey con origen/config original o declarar pérdida. Preservar intentos y no reemplazar datos censurados/negativos por éxitos.

### F1.2 Auditorías existentes

W1 HIST-01B, PARAM-01/03; W2 HIST-01A/02/03/05/06, LAYOUT-04, BRANCH-05/06; W3A RED-03, TMTO-01/02, RED-02, RED-05; Amendment RED-04 y PARAM-02. HIST-01A y B son modos/celdas, no duplicados permitidos de RunKey. Exigir set exacto de IDs, no sólo número. Reusar scripts/run_r15_local.py y scripts/r15_local_plan.py para audit/resume; preparar workspace o invocar auditor directamente con rutas del bundle original. Importar shards y validar shard-report.json, raw/receipts y cobertura antes de lanzar cola. No ejecutar run global a ciegas. Ejemplo W2, tras identificar rutas reales:

```bash
python -m experiments.r15_wave2_dataset \
 --shards "$W2_SHARDS" --configs "$W2_CONFIGS" \
 --execution-manifest "$W2_MANIFEST" --output "$OUT/wave2" \
 --controller-commit "$(git rev-parse HEAD)" --report "$OUT/wave2-audit.json"
```

W3A módulo equivalente; W1/Amendment según CLI propia. Instalar dependencias del lock y wheel original en worktrees/venvs aislados Python 3.13; no atribuir al wheel nuevo datos viejos. Sólo repetir celdas que fallen integridad y no puedan reconstruirse. Gate F1: 143.552 RunKeys internos auditados con cobertura exacta, o ledger de faltantes/invalidaciones que impide PASS R15 íntegro.

## 5. F2 — STAT-01

Mantener 24 celdas, 64 streams independientes por celda, 64 MiB/stream; 1.536 RunKeys y 96 GiB lógicos. Ocho construcciones: SHA512, SHA3-512, BLAKE2b-512, SHAKE256-512, R12.5-wide/deep/vector y broken-control; corpus counter, ff-tail, alternating. Conservar exactamente r15_stat_streams.py, hashes de chunks, seeds, raw window states y control defectuoso repetición de mitades; nunca envelope en el stream. No almacenar todos los streams: scratch acotado y logs/hashes persistentes.

Bloqueos reales: fuente local 16f363004284d7d2e50bb86b4c63e6d63db78694 no accesible por remoto en la revisión; rama r15-stat-tooling-v1 sí accesible. r15_stat_confirmatory.py no existe en la rama controladora; recuperar la fuente histórica en worktree separado. Log 106333528545: tipos de retorno incorrectos y accesos inválidos. En r15_stat_dataset.py se espera record.run_key inexistente en ConfirmatoryRecordR141; reconstruir desde campos y contrastar receipt, como F1. Enmienda pre-data de NIST exit 1 sólo si prueba de terminación y reporte válido. Verificar binarios, hashes, versiones, comandos, códigos de salida, logs, errores/timeout diferenciados. Cada worker NIST necesita directorio de trabajo aislado; ningún archivo compartido finalAnalysisReport.txt. Comenzar 1 worker. Smoke real con seed no confirmatoria, control defectuoso y estándar; comprobar que auditor final consume registro. Si fuente local no se recupera, fijar un commit de tooling corregido, documentar diff, identidad y enmienda antes de generar streams confirmatorios; no tocar semántica.

**Discrepancia de alcance:** prerregistro R14.1 enumera NIST STS, PractRand y TestU01 SmallCrush/Crush; plan local y auditor sólo exigen NIST STS 2.1.2 y PractRand pre0.95. Buscar una enmienda pre-data autorizada y documentada; no suponer que existe. Ejecutar ambas herramientas del plan local como mínimo. Si no hay enmienda válida, conservar veredicto R15 original parcial hasta ejecutar TestU01 bajo requisitos históricos o declarar alcance reducido sin falsear PASS. TestU01 no crea familias ni streams nuevos; verificar adaptación de bits, consumo, logs, análisis y límites, sin BigCrush.

Gate F2: RunKeys STAT con recibos, logs y hashes de stream, control negativo informativo, cálculo de anomalías por celda e intervalos/ajuste de multiplicidad. Si herramientas no disponibles, dataset parcial y límites explícitos; nunca rellenar métricas artificiales, tratar timeout como no-anomalía o reducir muestra para etiquetar PASS. No equiparar baterías con seguridad.

## 6. F3 — suite completa a anchura real (complemento prospectivo)

Namespace sigma-final-20261212-v1, manifiesto y fuente propia. Congelar JSON de diseño, adaptadores, corpus, reglas de medición, seeds y análisis antes de medir. Los datos R15 ya vistos no se utilizan para escoger retrospectivamente endpoints. Se autorizan sólo dos módulos complementarios (runner y análisis) si reutilizar EXP-01/05/06/07/09/10 no basta; no framework paralelo. Reutilizar experiments/common.py, runner.py, r15_estimators.py y política de recibos/ledgers. Los módulos propuestos experiments/final_suite.py y experiments/final_analysis.py son entregables pendientes, no existentes. APIs reales: sigma.v2, sigma.v3, SigmaContextV3.for_suite, evaluate_v3, digest_from_evaluation_v3, digest_file_v3, IncrementalSigmaV3, verify_full_v3, verify_structure_v3 y sigma/rounds/backends_v3.py; comprobar firmas antes de implementar. v2.2 usa presets oficiales. La instrumentación sigma/instrumentation.py captura entradas de oráculo: sólo muestras pequeñas aparte de timings (puede retener bytes). Nunca presentar presupuestos prorrateados de _scaled_observed como contadores reales.

### F3.1 Conformidad, corrección y robustez

Reproducir KATs v2.2, R12 y R12.5, consumidor independiente, suite de tests y fuzzing definidos en scripts/validate_project.py. Para cada uno de los 12 perfiles, comparar memoria vs archivo vs incremental si soportado, chunks, vacío, fronteras 1 MiB ±1, I/O irregular, error/cancelación, mismo contenido con distinta fragmentación, salida canónica y parseo. Backends aplicables byte a byte; no contar RealTime como algoritmo adicional.

Casos 0,1,63,64,65,4095,4096,4097,1048575,1048576,1048577 B, 8 semillas por tamaño/suite = 1.056 entradas base; variantes de ejecución no son muestras independientes. Probar contenido mutado, contexto/dominio distinto, alteración de estado, truncado/trailing bytes en envelope: rechazo según semántica (estructura-only no promete autenticidad). Tres divisiones de stream (1,4096,65536 B en pequeño; no 1 byte a gran tamaño, N/A por regla previa). 32 casos por suite para corrupción (4 clases x 8), 384 casos dirigidos; incluir regresión de fallo real. Reusar tests si cubren exactamente caso, citar vector y resultado. Probar recursos/spool/cancelación sin infraestructura nueva. Resultado 0 divergencias esperadas; cualquier divergencia detiene ruta afectada, no se oculta. No inventar capacidades para perfiles que no las soportan.

### D1 — difusión y dependencia a anchura real

17 construcciones (12 Sigma, 5 estándares) × 3 tamaños (64,1024,4096 B) × 3 corpus (uniforme, counter, alternante) × 512 pares independientes = **78.336 pares de evaluación**. Mismo mensaje y bit de entrada invertido en todas, orden aleatorizado por bloque; seed child por corpus/tamaño/replicación, no por suite para preservar emparejamiento. Contexto fijo por suite/corpus con dominio coherente; v2.2 t=17,k=3 cuando soportado; v3 deriva t,k, registrar ambos. Endpoint primario: Hamming normalizado de primeros 256 bits de salida bruta (primer estado publicado en Sigma, nunca envelope), referencia binomial ideal explícita y comparación pareada por corpus/tamaño. No inferir independencia de bits ni estados.

Secundarios: por estado/posición nativa y rama, histogramas, dependencia de pares de posiciones previamente seleccionados, tamaño real de salida, cambio de t/k, cambio de anchor y primer índice de divergencia cuando observable. Para comparar a igual índice absoluto usar trazas reales comunes y reportar cobertura; ventanas sólo se comparan directamente a igual longitud e índice; no rellenar estados ausentes, no seleccionar sólo pares que coinciden en t/k para endpoint primario. D1 es screening agregado, no SAC exhaustivo por bit ni evidencia de bits de seguridad. Pruebas per-bit/BIC existentes y BRANCH-05/06 aportan evidencia específica separada. Si vector más ancho, conservar métricas nativas y reportar proyección como tal. Bootstrap agrupado por par/mensaje, no por bit, 95% IC; ajustar familias de contrastes predeclaradas (Holm). Mostrar negativos, cobertura y N/A.

### B1–B8 — matriz de rendimiento, memoria, I/O y costes

| ID | Medición | Matriz | Observaciones previstas |
|---|---|---|---:|
| B1 | hash memoria | 17 × 5 tamaños (0,64 B,4 KiB,1 MiB,64 MiB) × 20 | 1.700 |
| B2 | archivo hot-cache | 17 × 4 tamaños (4 KiB,1 MiB,64 MiB,1 GiB) × 5 | 340 |
| B3 | incremental | 12 Sigma × 2 tamaños × 3 chunks × 5 | 360 |
| B4 | verificación completa | 12 Sigma × 2 tamaños × 10 | 240 |
| B5 | estructura-only v3 | 6 v3 × 2 tamaños × 10 | 120 |
| B6 | paralelismo | v2 tree serial/process 2/4 y 4 deep v3 serial/thread 2/4/process 2/4 × 2 tamaños × 10 | 460 |
| B7 | pico memoria y spool aislados | 12 × 3 tamaños (1 MiB,64 MiB,1 GiB) × 3 | 108 |
| B8 | profundidad/ventana | v2 6 × 3 t × 3 k × 3 tamaños × 16; v3 6 × 3 estratos t × 3 k × 3 tamaños × 16 | 5.184 |
| Total | sin warmups ni controles adicionales de coste | matriz nominal, N/A explícitos | **8.512** |

B2 estándares leen por chunks desde archivo (no comparación memory vs file); medir I/O incluido, no afirmar cold-cache sin control. B1 bytes preparados fuera del timer; t=17,k=3 v2.2; v3 parámetros derivados. Para 0 bytes latencia, no throughput. B3 tamaños 1/64 MiB, chunks 4/64 KiB/1 MiB, medir update, EOF y finalize por separado cuando API lo permita; checkpoints sólo con función existente, no equiparar a digest final. B4/B5 4 KiB/1 MiB: separar verificación total, estructura-only, verificación adyacente histórica (reusar si disponible) y envelope explícito; costes no equivalentes en garantías. B6 tamaños 1/64 MiB; limitar workers a núcleos disponibles y marcar N/A según preflight; comparar igual resultado, pool frío/caliente por separado, speedup=Tserial/Tp y eficiencia=speedup/p. B7 proceso nuevo por caso, RSS parent+workers cuando soportado, memoria Python aparte, peak spool/disco, método/unidades.

B8 tamaños 64 B/4 KiB/1 MiB, v2 t=2/17/32, k=2/3/4; v3 estratos t=[2–11],[12–21],[22–32], k=2/3/4. No forzar parámetros v3 ni cambiar suite: selección determinista de mensajes hasta 32.768 candidatos por suite/tamaño, contabilizar coste de selección aparte y declarar estratos sin cobertura. Cada estrato 16 entradas distintas; no usar estimaciones condicionadas como coste poblacional. Reportar coste por ronda/estado en función de t,k observado. Si una configuración v2 no es válida por contrato, N/A justificado.

Controles de coste adicionales y acotados: cuatro primitivas concatenadas en mismo mensaje (control del anchor), repetición SHA-512 domain-separated con contador e inclusión de mensaje según framing explícito de control (no declararlo Sigma). Sobre 64 B/4 KiB/1 MiB, 16 pares por tamaño frente a seis v3, dos condiciones predeclaradas: mismo número de invocaciones aproximado/registrado y, separadamente, presupuesto de wall-time calibrado en piloto sin datos confirmatorios. Registrar bytes por primitiva y salida, truncamiento sólo para métrica de difusión, no fingir igualdad de garantías. 6 × 3 × 16 = 288 pares por condición, 576 como máximo; no forman parte de 8.512 observaciones.

**Método:** una máquina física controlada suficiente para caracterización interna, CPU/ISA, RAM, OS, Python/OpenSSL, dependencia, wheel, governor/frecuencia, temperatura/carga, afinidad y storage registrados. Preparar archivos deterministas fuera de medición, reutilizar evitando llenar disco; máximo 1 GiB por archivo nuevo; limpiar temporales al verificar logs. Warmups no cuentan. Intercalar suites mediante orden determinista aleatorio, medir perf_counter_ns, CPU ns, bytes entrada/salida, peak RSS/spool, primitive calls/bytes en pasada instrumentada separada, parámetros efectivos, p50/p95 y dispersión con IC. Para celdas de 5 repeticiones p95 sólo descriptivo. Comparar en bloques emparejados, no mezclar hosts, no usar CPU-time como wall-time. Registrar timeout/error/cancelado, N/A predefinido y coste consumido; un fallo no se omite. Presupuesto por proceso/tiempo se calibra en smoke no confirmatorio y se fija antes de adquisición, sin modificar R15. No medir con profiler costoso activado y comparar con baseline sin profiler.

F3 termina con registros terminales de todas las celdas aplicables, diferencias de conformidad resueltas o declaradas y resultados reproducibles. Si piloto revela coste impracticable, congelar reducción explícita y prospectiva del complemento con razón, antes de consumir sus seeds; jamás cambiar R15 ni elegir sólo resultados favorables.

## 7. F4 — análisis, inferencia y síntesis científica

Ejecutar experiments/r15_final_closure.py con cinco datasets auditados y configs R14.1 efectivos sólo si cobertura exacta; comprobar que _expected_runkeys excluye ficheros auxiliares sin attack_id y que auditor usa configuraciones/bundles de adquisición, no índice obsoleto. Verificar r15-final-summary.json, r15-final-ledger.json, r15-locked-analysis-surface.json. La superficie actual no contiene necesariamente todos los IC bootstrap ni figuras renderizadas. Si R15 parcial, informe explícito de cobertura y tablas de celdas válidas sin etiqueta PASS. integrity_passed se refiere a integridad y completitud, no ausencia de ataques.

Consumir r15_estimators.py, r14_analysis.py y prerregistro: Clopper–Pearson 95%, límite unilateral 99% para cero eventos, Kaplan–Meier/Q50/RMST con tau predeclarado/común al comparar, bootstrap determinista 10.000, Holm, PARAM-02 permutaciones 5.000 y Pareto exacto. No imputar timeout como censura científica salvo regla previa; distinguir no-success, censored, timeout, error. No usar stress como estimable ni seleccionar regiones por resultado; si no hay seis puntos estimables, publicar límites y no ajustar pendiente primaria. No agrupar TMTO de anchuras/estrategias no comparables. Historial natural vs condicionado, asociación vs causalidad, layout values-only vs adaptive, efectos del fold, cobertura del vector; separar capas y modelos. Réplica es unidad estadística, no cada bit/evento interno; conteos y denominadores.

Entregables: reusar 15 figuras/9 tablas previstas en r14_analysis.py (tres figuras de aplicación reclasificadas según protocolo local). No crear otras 15 equivalentes. Resumen principal: cruces/coalescencia/truncamiento; búsquedas y ventana, pre/second/multitarget y censura; frontier TMTO; t,k y grinding; layout/fault/branch/diffusion; estadística/controles; rendimiento/memoria/parallel; matriz de límites/claims. Guardar CSV/JSON y gráfico derivado por dataset hash, código de análisis, configuración y seed. Informar tiempos y efectos con IC; no sólo p-values. EXP-xx mantienen versión y etiqueta piloto/histórico; no mezclar con R15 ni completar F7 histórico por defecto.

### Matriz de claims: cierre de objetivos

| Claims R13 | Evidencia | Veredicto permitido |
|---|---|---|
| C01–C03 | especificación, corpus, KAT, parser/fuzz, HIST-01 | formal/conformidad dentro de hipótesis |
| C04–C06 | HIST-01/02, RED/TMTO y reducción explícita | empírico reducido o ideal-model condicionado, no bits efectivos |
| C07 | paridad bytes/file/stream/backends y consumidor | conformidad interna; reproducción externa pendiente |
| C08–C09 | HIST-06/LAYOUT-04 y framing | formal/empírico bajo perfil |
| C10–C12 | BRANCH-05/06, D1, controles de fold | limitación/observación; no aditividad |
| C13–C14 | PARAM-01/02/03, B8 | hipótesis ideal vs distribución/grinding empíricos |
| C15 | límite Argon2id | no entropía/memory-hardness añadida |
| C16–C17 | PARAM-04/05/06 exploratorios si existen | abiertos/observaciones, no requisito |
| C18 | Ed25519, tests de firma y full verify | composición, no nueva seguridad de firma |
| C19–C20 | frontera documentada | no constant-time, ASIC/GPU/VDF/PoSW |

Cada claim recibe evidencia, commit, configuración, dataset hash, estimando, valor/intervalo, cobertura y estado formal / conditional / empirical / refuted / inconclusive / out-of-scope. Ninguna afirmación sin enlace a su prueba/dato. Comparar perfiles por frente de Pareto (coste, memoria, salida, propiedad medida) y decisiones conservar/usar sólo como baseline/descartar variante activa con justificación; no ranking global de seguridad. Un resultado nulo/adverso cierra pregunta si evidencia válida.

## 8. F5 — entrega y cierre definitivo

Un informe de resultados (adaptar paper/manuscript.md preservando v2.2 histórico), ledger de claims, índice de evidencia, informe de reproducibilidad y acta de revisión final. Contenido: construcción, diferencias v2.2/R12/R12.5, hipótesis/reducciones, diseño congelado, Q1–Q6 con métricas y resultados negativos, utilidad y límites, software disponible y datos. Un revisor diferente del autor comprueba muestras de cada familia, seeds, manifests, set de RunKeys, estimandos, gráficas regeneradas y que ningún claim exceda evidencia. Registrar defectos y resolución monótona, sin una serie nueva de auditorías de producto. Si no hay revisor independiente disponible, marcar limitación, no fabricar certificación.

**Dos veredictos independientes:** (i) R15 íntegro sólo con 145.088/145.088, 18 familias, identidad exacta y alcance de baterías reconciliado; (ii) cierre de investigación interno cuando se han agotado razonablemente los objetivos acordados y entregado informe, evidencia disponible, faltantes/causas y limitaciones. Se puede cerrar internamente con R15 parcial o hipótesis refutada, pero el informe no declarará PASS de R15 ni validación de seguridad. R16/review externo queda abierto como tal. No depender de aceptación editorial, publicación comercial ni certificación de producto.

## 9. Ruta de implementación: reutilizar, no multiplicar módulos

| Fase | Consumir | Cambios permitidos | Artefacto |
|---|---|---|---|
| F0 | inventario, local plan | download/checksum/archivo fuera Git | recovery-report.json |
| F1 | r15_data, r141_schema, auditores, run_r15_local | corrección mínima + regresión | cuatro datasets/ledgers |
| F2 | stat branch, adapters/streams, stat_dataset | tooling pre-data, pruebas e identidad | stat-summary/logs |
| F3 | EXP-01/05/06/07/09/10, v2/v3 facade, common/runner | hasta dos módulos nuevos y tests/config | final-suite raw/receipts/summary |
| F4 | r15_final_closure, r15_estimators, r14_analysis | completar render/integración | tablas, figuras y claim-ledger |
| F5 | paper y docs | informe y acta final | evidence-index + manuscript |

No lanzar scripts/run_r15_supervisor.sh ni run_r15_local.py run indiscriminadamente antes de importar y auditar datos. F0 precede todo; F1/F2/F3 pueden avanzar independientes después de preservación; F4 integra; F5 termina. Estados PLANNED/ACTIVE/COMPLETE/INCOMPLETE, con evidencia de salida. No hay fechas ficticias de ejecución. Las configuraciones propuestas son especificación de implementación, no configs R15. No se afirma que módulos complementarios existan ni que se haya ejecutado ninguna adquisición nueva.

## 10. Fuentes y trazabilidad

- [R15 local plan](../../experiments/r15-local-campaigns.json), [prerregistro R14.1](../../experiments/preregistration-v3-r141.md), [claims R13](../claims-evidence-v3-r13.md), [trazabilidad R15](../traceability-v3-r15.md).
- [R12.5](../../specification/sigma-v3-r12-5-history.md), [registro v3](../../sigma/suites/registry_v3.py), [presets v2.2](../../sigma/presets.py), [API v3](../../sigma/v3.py).
- W1 [recovery](https://github.com/alfredoVallejoM/sigma-framework/actions/runs/35599194732); W2 [merge](https://github.com/alfredoVallejoM/sigma-framework/actions/runs/35589380107/job/106397625341); W3A [merge](https://github.com/alfredoVallejoM/sigma-framework/actions/runs/35592806736/job/106552686401); [amendment](https://github.com/alfredoVallejoM/sigma-framework/actions/runs/35599571652); [STAT preflight](https://github.com/alfredoVallejoM/sigma-framework/actions/runs/35599597682/job/106333528545); [autopilot](https://github.com/alfredoVallejoM/sigma-framework/actions/runs/35619279454).
- Ramas de producto preservadas en campaign/sigma-dual-integrity-product-closure y campaign/ix0-oci-oras-adapter; su registro de etapas no gobierna SIGMA-FINAL.
