# Informe de reproducibilidad SIGMA-FINAL — en curso

Este informe entrega el artefacto de reproducibilidad exigido por [F5, §8 del plan](FINAL-EXPERIMENT-CAMPAIGN.md#8-f5--entrega-y-cierre-definitivo). Documenta evidencia obtenida y una reproducción concreta preparada; no es el acta de revisión final. Su corte operativo usa las observaciones de adquisición del 12 de diciembre de 2026 registradas en [closure-status.json](closure-status.json), la consulta posterior de procesos del host a las 18:21 UTC y los planes de entradas preservados. Incluye el fallo de ensamblado preliminar de las 19:17:26 UTC, su recuperación a las 19:26:08 UTC y la corrección operacional del plan V2, aún sin ejecución final combinada.

**Estado: R15 incompleto; investigación y reproducción final en curso.** Hay 143.552 RunKeys internos originales auditados. Falta el dataset STAT completo de 1.536 RunKeys auditados, completar y auditar los 88.864 casos del complemento F3, terminar la inferencia combinada y realizar su revisión interna final. R16 permanece abierto como revisión externa; no es un requisito de aceptación editorial que bloquee por sí mismo el cierre interno previsto en el plan. Este informe no declara PASS de R15, validación de seguridad ni resultados científicos finales.

## Qué se ha reproducido y qué demuestra

| Nivel | Evidencia actual | Alcance de la comprobación |
| --- | --- | --- |
| Recuperación F0 | 1.231 ZIP publicados; 1.224 directorios de shards, en dos dispositivos físicos | Disponibilidad y SHA256 frente a los digests publicados; no demuestra corrección científica |
| Identidad e integridad F1 | 143.552/143.552 RunKeys internos originales, sin duplicados | Bundles originales, configuraciones, fuentes/wheels, seeds, hash interno, bytes canónicos, receipts, selección de shards y ledgers |
| Ejecución F3 parcial | 30.512 registros auditados en copia cerrada: 10.528 pre-D1 y 19.984 D1 | C1/C2 y B1–B8/CONTROL completados; las 153 celdas D1 siguen parciales, sin inferencia por celda ni PASS global |
| Ejecución F2 | Negativo no confirmatorio completado; 24 registros STAT verificados en ocho shards cerrados | Herramientas, logs y resultados adversos preservados; aún no existe el dataset STAT confirmatorio auditado |
| Identidad y validación del análisis | Fuente enmendada congelada, 59 pruebas focalizadas y cinco gates de calidad pasados | Aceptación de implementación; no sustituye ejecutar la inferencia sobre todos los datos finales |
| Inferencia F4/F5 | Preliminar interno recuperado sin repetir inferencia; combinado sin ejecutar | Figuras, tablas y claims preliminares incompletos; revisión separada y resultados finales pendientes |

La evidencia reducida histórica sigue sometida a sus anchuras, presupuestos, modelos y endpoints originales. Los namespaces de pilotos, controles de humo y adquisición final son distintos. Los resultados v2.2/R12/R12.5 conservan su condición histórica; ni la recuperación de bytes ni el complemento a anchura real autorizan extrapolar seguridad más allá de lo medido.

## Recuperación de originales y custodia

F0 terminó su verificación de custodia a las 12:53:55 UTC. Se reconciliaron los 1.231 artefactos publicados con 1.238 entradas remotas: las siete restantes eran ajenas al inventario científico publicado. Los 1.224 shards se distribuyen en W1: 24, W2: 576, W3A: 240 y Amendment: 384. Los ZIP y sus extracciones originales permanecen separados de los datasets derivados auditados.

Las dos raíces de custodia son `/home/alfred/Documentos/python/sigma-framework-r15-local-data/recovery` (HDD, sdb1) y `/var/tmp/sigma-framework-final-recovery` (SSD, sda2). [recovery-report.json](/home/alfred/Documentos/python/sigma-framework-r15-local-data/recovery/recovery-report.json) registra la descarga, reconciliación y verificación en ambos discos; `records/ID.json` vincula cada ZIP, digest y extracción. [f1-audit-report.json](/home/alfred/Documentos/python/sigma-framework-r15-local-data/recovery/f1-audit-report.json) registra la auditoría completa, sus bundles, comandos, hashes de módulos y resultados por campaña.

F1 terminó a las 13:12:41 UTC. Se usó el bundle original de **cada** campaña: artefactos 10620158696, 10634150758, 10634929922 y 10638370961, respectivamente. W1/W2/W3A proceden de `80214afde29b3596af83265e18c1e2926e14dd2f`; Amendment, de `108f0434a07d85fd6798b1bdb1d306a6cb3293cf`. Los wheels particulares y raíces de ledger constan en el informe y en los cuatro summaries; no se sustituyeron por bundles locales nuevos. La comparación histórica incorrecta de `receipt.run_key` con un campo ausente del raw R14.1 se resolvió derivando la identidad de sus cuatro campos canónicos, sin modificar los originales, con regresiones de BRANCH-05 y RED-02.

Los datos auditados también existen en ambos discos. El intento derivado parcial sobre HDD y sus logs se conservaron al trasladar la fusión al SSD por coste de I/O; no constituye un dataset final alternativo. Los logs reales de F1 y su driver se conservan en [recovery/audit-logs](/home/alfred/Documentos/python/sigma-framework-r15-local-data/recovery/audit-logs). La primera línea de cada `wave1-audit.log`, `wave2-audit.log`, `wave3a-audit.log` y `amendment-audit.log` registra el comando ejecutado; `f1-audit-driver.py` documenta además la comprobación previa de todos los originales y la construcción de vistas mediante symlinks. Repetir una fusión requiere una salida derivada nueva, no sobrescribir estos resultados ni los raws originales.

## Fuentes congeladas y entorno

Hay tres identidades con funciones diferentes:

| Función | Fuente/tag | Evidencia conservada |
| --- | --- | --- |
| Adquisición del complemento F3 | `52c3a745184c00affccc24243ef740c261eb7d09`, `sigma-final-experiment-freeze-20261212-v1` | `freeze/execution-manifest.json`, wheel, bundle, archive, configuración y preflight originales |
| Análisis enmendado | `c5434ae0a4c61d5597ed8f8ffce69d0e856a3872`, `sigma-final-analysis-amendment-20261212-v1` | `analysis-freeze-v1/analysis-manifest.json`, fuente, bundle/archive y logs de validación |
| Corrección editorial F5-02 | `ad235425af6fae59c7ba287948482a38d60631eb`, `sigma-final-analysis-amendment-20261212-v2` | `analysis-freeze-v2/analysis-manifest.json`; sólo tres textos Q3/Q4/Q5, con prueba AST/bytes y revisión independiente |
| Adquisición STAT | `41e7585cab2b1a9a96052f21985ab2ed16ba004c`, `sigma-final-stat-tooling-20261212-v2` | Manifiestos de ejecución/herramientas y `confirmatory-v2/launch.json` |

La fuente histórica STAT `16f363004284d7d2e50bb86b4c63e6d63db78694` no pudo recuperarse durante esta ejecución. Se aplicó la alternativa de tooling corregido con identidad nueva autorizada por el plan; no se atribuyen los datos a ese commit inaccesible. El [plan local](../../experiments/r15-local-campaigns.json) conserva ambas identidades. Entre el tooling local v1 y v2 cambiaron únicamente el runner, auditor, preflight y sus pruebas: el generador, corpus, configuraciones y seeds quedaron intactos. La [comprobación AST](/tmp/sigma-final-stat-data/pilot-final-source-equivalence.json) conserva la equivalencia de diez funciones de selección, escritura, ejecución de baterías y lectura de evidencia. El bundle v2, fijado antes de adquirir los streams confirmatorios, está preservado en [HDD](/home/alfred/Documentos/python/sigma-framework-r15-local-data/final-stat-data/final-tooling-v2/stat-tooling-source.bundle) y [SSD](/var/tmp/sigma-framework-final-stat-data/final-tooling-v2/stat-tooling-source.bundle); su SHA256 es `464f79654053dd35a9f2b31b63b712ed221b3a0d6ccd164f3cc5ed29d924e7b4`.

El wheel de adquisición F3 conserva su SHA256 `25a2a472…`; la configuración canónica, `ed8c0158…`. El archivo de análisis enmendado conserva `98373a7c…`. Las identidades completas y la distinción entre hash de bytes y hash JSON canónico están en los manifiestos y sus informes de custodia, no se infieren del nombre de una ruta.

El freeze de adquisición está preservado en [HDD](/home/alfred/Documentos/python/sigma-framework-r15-local-data/final-supplement-freeze) y [SSD](/var/tmp/sigma-framework-final-supplement-freeze), con `freeze-file-inventory.json` y `freeze-custody-report.json`. Su manifiesto de bytes es `3eb1c362…`. El freeze del análisis tiene copias completas de 491 archivos y 16.194.295 bytes en [HDD](/home/alfred/Documentos/python/sigma-framework-r15-local-data/final-analysis-freeze-v1) y [SSD](/var/tmp/sigma-framework-final-analysis-freeze-v1). Se releyeron todos los 490 archivos referenciados y el manifiesto `1552ec35…`, además de verificar bundle/tag/commit. Sus [inventario](/home/alfred/Documentos/python/sigma-framework-r15-local-data/final-analysis-freeze-v1-inventory.json) e [informe de custodia](/home/alfred/Documentos/python/sigma-framework-r15-local-data/final-analysis-freeze-v1-custody.json) son sidecars y no alteran el freeze.

Se conservó el fallo original de mypy por una anotación local ausente en `output`, su log y el gate fallido. El recheck terminó a las 18:01:07 UTC: Ruff, formato, mypy, pytest (**59 passed in 11.54s**) y preflight pasaron. La evidencia AST registra que la corrección de tipo y formato no cambió cálculos. La [nota de estado separada](/home/alfred/Documentos/python/sigma-framework-r15-local-data/final-analysis-freeze-v1-status-note.json) aclara que algunos campos anidados de `analysis_amendment` preservan historia de preparación; el resultado vigente es `validation.status=passed` y `quality/quality-recheck-status.json`.

Además, los controles semánticos exigidos por F3.1 terminaron el 2026-12-12T18:36:34.702599+00:00 con resultado correcto: baseline v2.2, regeneración y comparación de los corpus R12/R12.5 mediante el consumidor independiente, y 10.000 mutaciones para cada uno de los 13 códecs (130.000 en total). La prueba de integración existente sólo ejercitaba 100 mutaciones por códec; ahora se ejecutó el alcance completo de `scripts/validate_project.py`. El [informe y comandos ejecutados](/tmp/sigma-framework-final-data/semantic-validation-20261212/report.json) conservan los logs y sus hashes. Los cinco scripts usados coinciden byte a byte con la fuente de adquisición congelada `52c3a745…`; no se instalaron dependencias ni se alteró el entorno activo. Esta ejecución completa esas comprobaciones semánticas concretas, sin atribuirse el resto del validador histórico ni repetir sus gates de producto.

La custodia verificó que el wheel instalado de adquisición seguía intacto: 225 archivos comparados contra su wheel y 146 módulos Python auxiliares iguales en la fuente enmendada. El análisis nuevo **se ejecuta desde el archivo congelado mediante `runpy`, usando el entorno original**, sin instalar otro wheel ni sustituir sus helpers.

El entorno registrado usa CPython **3.13.18**. `freeze/r14-v3-py313.txt` fija las dependencias de análisis y `freeze/installed-requirements.txt` conserva todas las versiones resueltas y la referencia al wheel; entre ellas NumPy 2.4.4, SciPy 1.17.1, Matplotlib 3.10.9 y argon2-cffi 25.1.0. OpenSSL, CPU/ISA, afinidad, almacenamiento y estado de la máquina constan en `acquisition/environment.json`. Los límites F3 congelados son 1.800 s por caso, 4 GiB y un máximo de cuatro workers; las medidas instrumentadas de primitivas se mantienen separadas de los endpoints temporizados.

La restauración **no es completamente offline**: no se archivaron todas las wheels de terceros ni el intérprete como un repositorio offline autocontenido. Se necesita Python exacto y los pins en el cache de uv o en un índice disponible. El manifiesto conserva `artifact_path` y `dependency_lock_path` absolutos bajo `/tmp/sigma-framework-final-data/freeze`; `installed-requirements.txt` también referencia allí el wheel. Debe restaurarse esa ruta en una sesión aislada o verificarla si ya existe. No se corrigen las rutas editando manifiestos, raws o receipts.

## Ejecuciones y límites al corte observado

El gate de benchmarks terminó a las **17:53:07 UTC** con 10.528 registros: C1=1.056, C2=384; B1=1.700, B2=340, B3=360, B4=240, B5=120, B6=460, B7=108, B8=5.184 y CONTROL=576. Todos constan como `success` y sus RunKeys corresponden exactamente al diseño de esas fases. Se preservaron antes de que D1 pudiera reemplazar el ledger/resumen: [snapshot HDD](/home/alfred/Documentos/python/sigma-framework-r15-local-data/recovery/milestones/f3-benchmarks-20261212T175307Z) y [snapshot SSD](/var/tmp/sigma-framework-final-recovery/milestones/f3-benchmarks-20261212T175307Z). El paquete de 2.160.445 bytes incluye ledger, resumen, logs completos de ambas etapas terminadas, entrada del supervisor y procedencia. Es custodia del hito, no de todo el raw F3.

A las **18:54:48 UTC** terminó además la custodia completa de esos 10.528 casos en un paquete separado: [HDD](/home/alfred/Documentos/python/sigma-framework-r15-local-data/recovery/milestones/f3-pre-differential-data-20261212T185314Z) y [SSD](/var/tmp/sigma-framework-final-recovery/milestones/f3-pre-differential-data-20261212T185314Z). Contiene sus 10.528 raws, 10.528 receipts y 10.528 logs cerrados, 18 caches B8, entorno y freeze original. El auditor instalado de adquisición reprodujo en una copia independiente el ledger y resumen del hito byte a byte; los orígenes seleccionados permanecieron estables. El [informe de custodia](/home/alfred/Documentos/python/sigma-framework-r15-local-data/recovery/milestones/f3-pre-differential-data-20261212T185314Z/custody.json) registra readback de los 31.628 miembros en ambos dispositivos. El archivo comprimido ocupa 22.020.427 bytes y su SHA256 es `e55bce114945b93c8fd47549d5d87e4784120d55798cc80de7ec5939b1cd35b7`. Esta copia excluye D1: la auditoría parcial conserva 78.336 casos faltantes e `integrity_passed=false`.

El snapshot deja `integrity_passed=false` y 78.336 casos D1 pendientes: su PASS se limita a la ejecución e integridad de las fases completadas. A las 18:14:54 UTC se observaron 5.722 raws D1 y 16.250 raws totales; son conteos de archivos atómicos, aún sin el gate global de receipts/ledger de 88.864 casos. Una consulta **del host**, no sólo del sandbox ni de JSON de estado, confirmó a las 18:21 UTC el supervisor PID 988785 y el proceso D1 PID 1090298. Es una observación temporal, no garantía de continuidad posterior.

El corte posterior de las **19:50:17.311383 UTC** conserva **19.984 casos D1** cerrados junto a los 10.528 anteriores, en [HDD](/home/alfred/Documentos/python/sigma-framework-r15-local-data/recovery/milestones/f3-partial-differential-data-20261212T195017Z) y [SSD](/var/tmp/sigma-framework-final-recovery/milestones/f3-partial-differential-data-20261212T195017Z). La selección sigue las identidades congeladas y exige raw, receipt y log cerrado anteriores al corte; no filtra por resultado. D1 intercala sus 153 celdas: todas conservan entre 119 y 149 de sus 512 casos previstos, ninguna está completa. El auditor original instalado, ejecutado únicamente sobre la copia, valida 30.512 casos y deja exactamente 58.352 D1 faltantes, raíz parcial `dc51d915d22a65ed6e88366c55ee19ca27b8a13383d13185dd7dd83db104726b` e `integrity_passed=false`.

El [informe de custodia](/home/alfred/Documentos/python/sigma-framework-r15-local-data/recovery/milestones/f3-partial-differential-data-20261212T195017Z/custody.json) registra la relectura completa de los 91.583 miembros por copia y estabilidad de las fuentes seleccionadas; el archivo comprimido tiene 57.141.536 bytes y SHA256 `1f9dbe9c266507096cd5fd8af9958ccc96f7534678b12ef49d1478ba045b241a`. La [verificación posterior del agente principal](/tmp/sigma-framework-final-data/partial-differential-custody-root-review-v1.json) contrasta ambos archivos, hashes de sidecars, identidades de todos los miembros y 57 muestras de payload por dispositivo. Este hito preserva evidencia parcial; no altera la adquisición viva ni reduce el diseño de 88.864 casos.

La [revisión independiente de D1](/tmp/sigma-f5-independent-d1-review-v1/D1-sample-review-report.json) tomó la primera réplica disponible en cada celda congelada: 153 registros de 17 construcciones, correspondientes a **nueve entradas pareadas**, no a 153 mensajes independientes. Reproduce seed, input, bit flip y popcount del XOR conservado; los 45 casos de hashes estándar se contrastaron directamente con `hashlib`. En los 108 Sigma comprueba preparación de anchors y parámetros con helpers congelados, además de aritmética, forma y cobertura de las distancias nativas, de trazas y ramas. Los estados originales/mutados y sus XOR internos no se guardaron: esas distancias internas de Sigma no pueden recalcularse desde sus conteos. No se reevaluaron trayectorias Sigma, adquirieron casos, estimaron celdas parciales ni ejecutaron bootstraps. La [comprobación posterior del agente principal](/tmp/sigma-framework-final-data/root-D1-independent-review-check-v1.json) verificó los 153 tríos raw/receipt/log y sus XOR de proyección; no se reprodujo un defecto en ese alcance limitado. La primera adenda D1, cerrada a las 20:09:25 UTC, sus nueve auxiliares y comprobaciones de procedencia tienen copias verificadas en [HDD](/home/alfred/Documentos/python/sigma-framework-r15-local-data/final-independent-review-partial-D1-v1) y [SSD](/var/tmp/sigma-framework-final-independent-review-partial-D1-v1): 18 archivos y 1.732.911 bytes por copia, incluidos inventario y custodia. La conservación anterior del acta preliminar permanece intacta.

Una [reproducción posterior de trayectorias](/tmp/sigma-f5-D1-trajectory-reproduction-v1/trajectory-reproduction-report.json), ejecutada entre las **20:42:02 y 20:42:03 UTC**, reevaluó 12 casos Sigma ya existentes de 1.024 B/uniform, réplica 6: un único par de mensajes compartido por las doce construcciones. En una pasada se hicieron 24 llamadas a `evaluate_message` del motor congelado, sin reutilizar `_diffusion` ni `_distance` para las métricas. La aritmética separada reprodujo exactamente los 19 campos científicos de cada raw, incluidos los arrays completos: 33 posiciones nativas, 208 entradas de traza y 432 distancias de ramas. Se conservaron los parámetros t/k distintos de las seis construcciones v3. Los 147 módulos Python instalados y los 36 raws/receipts/logs seleccionados permanecieron byte a byte iguales antes y después.

La [verificación del agente principal](/tmp/sigma-framework-final-data/root-D1-trajectory-review-check-v1.json) contrastó hashes canónicos de los campos, bindings y las 48 entradas de inicio/fin sin duplicados. Esta comprobación reconstruye estados desde inputs deterministas con **el mismo motor Sigma**, sin ser una implementación independiente ni recuperar los estados originales no persistidos; puede conservar defectos compartidos. El helper v2.2 calcula digest y traza por separado internamente, conducta original declarada. Los 0,598 s de CPU y 1,182 s de pared son diagnósticos de validación, no observaciones de benchmark. No se emitieron nuevos raws, receipts, mediciones científicas, estimaciones ni bootstraps; las celdas y el cierre global siguen incompletos. La segunda adenda, sus ocho auxiliares, los 36 originales seleccionados y el control del coordinador tienen copias verificadas en [HDD](/home/alfred/Documentos/python/sigma-framework-r15-local-data/final-independent-review-D1-trajectories-v1) y [SSD](/var/tmp/sigma-framework-final-independent-review-D1-trajectories-v1): 48 archivos y 326.928 bytes por copia, incluidos inventario y custodia. La revisión anterior conserva su custodia independiente.

El preliminar F4 comenzó a las **18:05:41 UTC** con los 143.552 registros originales auditados, **sin STAT ni F3**. Se observaron en el host sus PIDs 1099588/1099589 a las 18:21 UTC y terminó **failed a las 19:17:26 UTC**. [Su lanzamiento](/tmp/sigma-framework-final-data/analysis-internal-preliminary-launch.json), [estado](/tmp/sigma-framework-final-data/analysis-internal-preliminary-status.json) y [log](/tmp/sigma-framework-final-data/analysis-internal-preliminary.log) conservan el intento. El cálculo R15 dejó [r15-analysis.json](/tmp/sigma-framework-final-data/analysis-internal-preliminary-v1/r15-analysis.json), de 4.717.585 bytes y SHA256 `e0b20e783e535cc75fd32003bbaed7ad4237bfd2c5415f304e3c9281eeef08b0`, antes del fallo posterior al ensamblar el ledger de claims. Su cobertura sigue siendo 143.552/145.088, sin STAT ni F3; no es inferencia combinada final ni una salida preliminar completamente ensamblada.

La causa operacional fue usar como `--source-root` `/tmp/sigma-framework-final-data/analysis-freeze-v1/source`, una extracción del tar sin `.git`: `claim_ledger` ejecutó `git rev-parse HEAD` allí y Git devolvió exit 128 (el proceso de análisis terminó con exit 1). Se conserva ese fallo y su salida. La corrección mantiene exactamente la fuente/tag `c5434ae0…`, los cálculos, las configuraciones y el entorno de adquisición: usar un checkout Git limpio y detached del bundle congelado para el archivo ejecutado y `--source-root`. El nuevo checkout [analysis-source-git-v1](/tmp/sigma-framework-final-data/analysis-source-git-v1) tiene HEAD `c5434ae0a4c61d5597ed8f8ffce69d0e856a3872`, `.github` excluida y 466 archivos fuente coincidentes con el paquete congelado; la [verificación de restauración](/tmp/sigma-framework-final-data/analysis-git-source-restoration-verification-v1.json) registra además los 490 archivos del freeze comprobados.

A las **19:26:08 UTC** terminó la recuperación en una salida nueva, [analysis-internal-preliminary-resumed-v1](/tmp/sigma-framework-final-data/analysis-internal-preliminary-resumed-v1). [recovery-provenance.json](/tmp/sigma-framework-final-data/analysis-internal-preliminary-resumed-v1/recovery-provenance.json) registra la ejecución de la cola de presentación de las mismas funciones congeladas, sin recalcular la inferencia, preservando el JSON original byte a byte. Se produjeron 15 figuras, nueve tablas y 20 entradas de claims preliminares. El [evidence-index.json](/tmp/sigma-framework-final-data/analysis-internal-preliminary-resumed-v1/evidence-index.json) conserva SHA256 `8887a1565d5d63e8d437b4fa72c0d5629cd7e023afdcd88bd334cd4d0b511d6b` y revisión separada pendiente. **Preliminar recuperado, explícitamente incompleto:** conserva 143.552/145.088, los 1.536 STAT ausentes y ningún complemento F3; los ocho STAT canónicos adquiridos por separado no se incorporaron a este output. Recuperar su presentación no ejecuta el combinado final ni constituye PASS de R15.

El [estado de recuperación](/tmp/sigma-framework-final-data/analysis-internal-preliminary-recovery-status-v1.json) registra el exit 0. Su custodia terminó a las **19:28:32 UTC**, en un paquete nuevo separado del freeze inmutable: [HDD](/home/alfred/Documentos/python/sigma-framework-r15-local-data/final-analysis-preliminary-recovery-v1) y [SSD](/var/tmp/sigma-framework-final-analysis-preliminary-recovery-v1). Se conservaron 95 archivos incluido el [inventario](/home/alfred/Documentos/python/sigma-framework-r15-local-data/final-analysis-preliminary-recovery-v1/inventory.json), con 94 archivos de payload y 29.051.084 bytes: fallo original, 83 salidas recuperadas y comprobaciones operacionales. El [informe de custodia](/home/alfred/Documentos/python/sigma-framework-r15-local-data/final-analysis-preliminary-recovery-v1/custody.json) registra la verificación en ambos discos. Las muestras regeneradas y la revisión interna se documentan aparte; este hito acredita conservación y recuperación operacional, sin adelantar su veredicto científico.

La matriz STAT completa se inició a las **18:13:42 UTC**: **1.536 streams, 512 shards, cuatro workers**, sin reducir la matriz. Al corte de las **18:14:54 UTC había cero registros terminales confirmatorios**; esto no se convierte en un conteo actualizado por el mero transcurso del tiempo. La consulta del host de las 18:21 UTC encontró supervisor PID 1105030, controlador PID 1105045 y los cuatro workers PID 1105050–1105053. [launch.json](/tmp/sigma-final-stat-data/confirmatory-v2/launch.json) conserva comandos, cwd, entorno, fuentes y gates; [status.json](/tmp/sigma-final-stat-data/confirmatory-v2/status.json) registra el check inicial pasado y la adquisición en curso. El supervisor prevé una auditoría exacta de STAT una vez terminados los 512 shards. No se relanza mientras existe la ejecución real.

La [observación de aislamiento de las 18:24:47 UTC](/tmp/sigma-final-stat-data/confirmatory-v2/runtime-isolation-observation-20261212T1824Z.json) añade evidencia del controlador: cuatro workers vinculados a cuatro procesos NIST nativos vivos, cuatro directorios de trabajo distintos y binario/argumento `1048576` verificados. Es evidencia operacional de aislamiento, sin afirmar streams completados ni actualizar el conteo confirmatorio.

El [primer hito confirmatorio verificado](/tmp/sigma-final-stat-data/confirmatory-v2/first-record-verification.json), a las 18:42:30 UTC, contiene cuatro registros canónicos SHA512/counter (réplicas 0–3), todos con ambas baterías completadas y PractRand reportando 64 MiB. Se comprobaron raw/receipt, identidad, seed, configuración, fuente/wheel/binarios y los tres sidecars; NIST conserva 0, 1, 1 y 0 líneas marcadas, respectivamente, y PractRand no reportó FAIL ni suspicious. `adjusted_anomaly_rate` permanece ausente (`null`). Es un hito de ejecución, sin conclusión por celda ni auditoría global de los 1.536. En ese hito, cada shard contenía uno de sus tres registros previstos. La custodia preserva 29 archivos y 179.838 bytes en [HDD](/home/alfred/Documentos/python/sigma-framework-r15-local-data/final-stat-data/supplement-first-confirmatory-v2-20261212) y [SSD](/var/tmp/sigma-framework-final-stat-data/supplement-first-confirmatory-v2-20261212), con readback completo. Se verificaron los hashes retenidos y los bytes de logs; los streams temporales no se almacenaron ni regeneraron.

El [segundo hito verificado](/tmp/sigma-final-stat-data/confirmatory-v2/second-record-verification.json), a las **19:11:31 UTC**, añade cuatro registros SHA512/ff-tail (réplicas 0–3), terminados entre las 19:09:16 y las 19:10:08 UTC. NIST conserva 1, 1, 1 y 3 líneas marcadas; PractRand completó 64 MiB en cada réplica, con cero FAIL y una línea suspicious en la réplica 1. Los cuatro indicadores crudos de anomalía son verdaderos y el endpoint ajustado sigue `null`. Los ocho registros acumulados tienen verificación individual y custodia, con 1.528 streams aún pendientes y sin auditoría global. Estos cuatro shards contenían dos de sus tres registros previstos. El segundo snapshot conserva 29 archivos y 180.140 bytes en [HDD](/home/alfred/Documentos/python/sigma-framework-r15-local-data/final-stat-data/supplement-second-confirmatory-v2-20261212) y [SSD](/var/tmp/sigma-framework-final-stat-data/supplement-second-confirmatory-v2-20261212); los lectores comprobaron también los pares copiados y sus rutas de evidencia. Se preservan las señales adversas y los límites del hito, sin inferencia por celda ni regeneración de los streams temporales.

El [primer hito de shards completos](/tmp/sigma-final-stat-data/confirmatory-v2/first-complete-shards-verification.json), verificado a las **19:38:54 UTC**, reúne 12 registros en los shards 000–003: counter, ff-tail y alternating, réplicas 0–3. Los cuatro alternating nuevos conservaron NIST 1, 0, 1 y 1 líneas marcadas; PractRand completó 64 MiB en cada uno sin FAIL ni suspicious. Se revalidaron los ocho registros previos y los cuatro reportes, ledgers y logs de driver cerrados, con selección exacta de tres RunKeys por shard. El snapshot de 82 archivos y 504.046 bytes tiene copias verificadas en [HDD](/home/alfred/Documentos/python/sigma-framework-r15-local-data/final-stat-data/supplement-first-complete-shards-v2-20261212) y [SSD](/var/tmp/sigma-framework-final-stat-data/supplement-first-complete-shards-v2-20261212). Quedan 1.524 streams y la auditoría global; cada una de estas tres celdas sólo tiene cuatro de sus 64 réplicas. Este hito no emite una conclusión por celda ni incorpora datos al preliminar F4 ya preservado.

El [hito siguiente de ocho shards completos](/tmp/sigma-final-stat-data/confirmatory-v2/next-complete-shards-verification.json), verificado a las **20:47:23 UTC**, revalida los doce anteriores y añade doce SHA512 de las réplicas 4–7, en shards 004–007. NIST conserva flags counter **3, 1, 0, 1**; ff-tail **1, 1, 0, 0**; alternating **0, 1, 0, 0**. PractRand reporta 64 MiB en los doce, cero FAIL y un `mildly suspicious` en alternating/réplica 4. En ese registro NIST=0 y FAIL=0, por lo que `raw_anomaly_indicator=false` respeta el endpoint congelado `bool(nist_flags or practrand_fail)`; `suspicious` se conserva aparte y no entra en ese OR. El log conserva el p original, sin campo de p-equivalencia calculada; `adjusted_anomaly_rate` permanece `null`. No se cambió el endpoint después de observar datos.

La nueva custodia contiene únicamente los cuatro shards recién cerrados y su metadata: **79 archivos de payload y 525.017 bytes**, verificados en [HDD](/home/alfred/Documentos/python/sigma-framework-r15-local-data/final-stat-data/supplement-next-complete-shards-v2-20261212) y [SSD](/var/tmp/sigma-framework-final-stat-data/supplement-next-complete-shards-v2-20261212), además de sus sidecars de inventario, custodia y verificación. El lector comprobó los doce pares copiados y cuatro ledgers en cada destino; el [control del coordinador](/tmp/sigma-final-stat-data/confirmatory-v2/root-next-complete-shards-review.json) recalculó ambos inventarios y sus 79 hashes de payload por copia, sidecars y 136 archivos fuente de los ocho shards. Los suplementos anteriores y el índice original de 607 archivos siguen intactos. Son **24 registros verificados y 1.512 pendientes**: cada una de estas tres celdas SHA512 sólo tiene ocho de sus 64 réplicas, sin inferencia por celda ni auditoría global de 1.536. Los workers continúan en shards 008–011 y los streams temporales no se regeneraron ni almacenaron para esta verificación.

El negativo **1000005** terminó como ejecución **no confirmatoria** a las 18:09:48 UTC. Se generaron 64 MiB, NIST STS completó 512 secuencias y PractRand terminó anticipadamente tras reportar 1 MiB: completar este smoke no significa que PractRand consumiera los 64 MiB. Se conservaron 160 líneas marcadas por NIST, 41 FAIL y cinco suspicious de PractRand, además de logs y verificación independiente; no se convirtieron en un resultado favorable. El auditor global rechazó su RunKey fuera del plan, como debía. Hay [copia HDD](/home/alfred/Documentos/python/sigma-framework-r15-local-data/final-stat-data/supplement-pilot-v2-1000005) y [copia SSD](/var/tmp/sigma-framework-final-stat-data/supplement-pilot-v2-1000005), 270 archivos y 83.941.171 bytes por copia. El control estándar SHA512 completo también conserva sus flags adversos. El smoke negativo anterior interrumpido antes de completar NIST y con exit 143 permanece como intento fallido de causa no establecida.

El alcance efectivo de baterías es **NIST STS 2.1.2 y PractRand pre0.95**, bajo la enmienda histórica anterior a datos `aa298340…`. **TestU01 no se ejecutó**; sigue siendo continuación descriptiva y no cuenta como batería adquirida. La proyección aproximada de 22,16 días a cuatro workers procede de prefijos y una batería estándar; no mide throughput confirmatorio completo. D1, inferencia preliminar y STAT compartieron las cuatro CPU locales durante su intervalo concurrente, después de terminar los benchmarks temporizados. No se usa cómputo externo pagado.

El usuario confirmó expresamente tanto **«Completar el diseño íntegro»** como **«Ejecutar STAT íntegro, unos 22 días»**; la confirmación quedó registrada a las 20:34:39 UTC en `closure-status.json`. Se conserva la matriz de 1.536 streams y 512 shards con cuatro trabajadores locales. La duración sigue siendo una estimación aproximada, sin fecha garantizada de terminación; esta autorización de ocupación prolongada no cambia fuentes, semillas, endpoints ni exige nueva adquisición de casos ya válidos.

La revisión puntual F5-02 reprodujo una discrepancia entre las etiquetas Q3/Q4/Q5 del reporte congelado y SIGMA-FINAL §2. La [prueba del delta editorial](/tmp/sigma-framework-final-data/analysis-editorial-v2-validation/root-editorial-delta-proof.json) y la [revisión independiente](/tmp/sigma-f5-Q-label-editorial-review-v2/independent-editorial-review.json), SHA256 `e6eebce206ef9881e017728adf3d3b8e686f868485e2e89aef8d4c502c385154`, verifican que sólo cambian tres strings de `write_report`: toda la fuente restante y el AST restaurado son idénticos. El reporte de prueba cambia únicamente esas tres filas; no se ejecutó inferencia, adquisición ni regeneración de figuras. La fuente editorial SHA256 es `57b80cf0f6c882f48ff8e72f2ccfbe334213c9dafc3cf9fc0e7f61b343ac4e93`. El preliminar, la fuente/tag V1 y sus custodias permanecen intactos. El [manuscrito §11](../../paper/manuscript.md) explicita la correspondencia canónica Q1–Q6; el [acta](final-internal-review.md) registra el defecto y su resolución editorial.

El freeze editorial V2 quedó custodiado a las **21:40:15 UTC**: **510 archivos / 16.878.337 bytes** en [HDD](/home/alfred/Documentos/python/sigma-framework-r15-local-data/final-analysis-freeze-v2) y [SSD](/var/tmp/sigma-framework-final-analysis-freeze-v2), con readback completo en dos dispositivos. El manifiesto tiene SHA256 `663eea7dafe7c56681fd54ae8e766b8adc5e77d051b5a3461231c429d1be53bb`; el bundle, `32e4e539c70d8d4eb652deea46fb1789f34e299a0fe6f4c3eb1c0a0dd35e3d77`; el inventario lateral, `1f76e013b3d24c66a442c1578bb0fba141aefeba6485f6488d0ee9fb6712e023`; y la custodia lateral, `2840c5d819e6f8d133f56414dd1a8116c742696dff1efc1c1a24b9c80f63bb67`. La [verificación root independiente](/tmp/sigma-framework-final-data/analysis-editorial-v2-validation/root-freeze-custody-review.json) recalculó los 1.020 hashes de payload copiados, cuatro sidecars, los 468 archivos del checkout Git V2 y 225 miembros del wheel instalado. El checkout está limpio y excluye `.github`; los tags V1 y la adquisición siguen intactos. Las 59 pruebas pertenecen a la validación numérica V1 conservada como historia; no se atribuyen a una nueva ejecución V2. El primer intento del constructor, detenido por confundir hash de bytes con JSON canónico, queda preservado y no ejecutó adquisición ni análisis científico.

## Entradas finales concretas y comandos preparados

[final-input-plan.json](/tmp/sigma-framework-final-data/final-input-plan.json), preparado a las 18:21:55 UTC, permanece inmutable con SHA256 `c91ff4a778624129d6d6eb9a0f053d992045ad7d6d2ac345292c0af48d1aa16d`. Conserva hashes de configuraciones, summaries y ledgers, además de gates anteriores y posteriores. Su preparación recompuso las cuatro cadenas de ledger y contrastó sus summaries: 143.552 claves únicas, faltantes exactamente los 1.536 STAT, sin releer raws para esa preparación.

El plan V2 conservado es [final-input-plan-git-source-v2.json](/tmp/sigma-framework-final-data/final-input-plan-git-source-v2.json), SHA256 `d6aa36b1c79e072e590136f3a1840fecd0c1ee334fbb98608d85cba60465c022`. Deriva del V1 cambiando **sólo dos argumentos del comando científico**: ruta del archivo ejecutado y valor de `--source-root`, ambos al checkout Git congelado. Conserva los cinco datasets originales, cardinalidades, configuraciones, comando de integridad y gates; añade la procedencia del plan anterior, fallo, resolución y comprobaciones del checkout/bundle. Su estado sigue `PREPARED_NOT_EXECUTED_WAITING_FOR_REQUIRED_ACQUISITIONS`, con `commands_executed=false`: la recuperación separada del preliminar no ejecutó este plan final. Los campos de `operational_revision` registran el estado al preparar la corrección, anterior al hito de recuperación documentado arriba.

El plan operativo vigente es [final-input-plan-editorial-source-v3.json](/tmp/sigma-framework-final-data/final-input-plan-editorial-source-v3.json), SHA256 `b4d845d07ca392ace3537543477d6c54afbff300488660b99c7b3dd3a41f073f`. Deriva del V2 cambiando sólo los argumentos científicos 4 y 18 al checkout Git V2 y la identidad de análisis a `ad235425…`; registra la errata editorial F5-02, sin cambiar cálculos, cinco datasets, configuraciones, cardinalidades, comando de integridad ni gates. Conserva el V2 y su resolución operacional como historia. Los comandos finales no se han ejecutado (`commands_executed=false`); completar la custodia editorial tampoco completa las adquisiciones ni la inferencia combinada.

Los **cinco** datasets finales previstos son estos; los cuatro internos son los originales recuperados, no intentos locales de adquisición:

| Dataset | Ruta final | Unidades |
| --- | --- | ---: |
| W1 | `/var/tmp/sigma-framework-final-recovery/audited/wave1` | 8.256 auditadas |
| W2 | `/var/tmp/sigma-framework-final-recovery/audited/wave2` | 49.664 auditadas |
| W3A | `/var/tmp/sigma-framework-final-recovery/audited/wave3a` | 74.240 auditadas |
| Amendment | `/var/tmp/sigma-framework-final-recovery/audited/amendment` | 11.392 auditadas |
| STAT | `/tmp/sigma-framework-r15-local-data/datasets/stat` | 1.536 esperadas; dataset auditado aún pendiente |

Las configuraciones R15 se toman del bundle original W1 recuperado, cuyo `stat-01.json` y manifiesto también están ligados al plan de entradas. **No** se usa `final-suite-config.json` como configuración R15, ni se sustituyen los cuatro datasets internos por `/tmp/sigma-framework-r15-local-data/datasets/{wave1,wave2,wave3a,amendment}` o por shards de intentos anteriores. El complemento F3 de 88.864 casos entra por `--suite-workspace`, separado de los 145.088 RunKeys R15.

Los siguientes comandos son instrucciones revisadas, **no ejecutadas para redactar este informe**. Los de cierre/inferencia sólo se ejecutarán después de completar STAT y su auditoría exacta, completar D1 y la auditoría F3 global, conservar ambos conjuntos estables en dos discos, verificar las identidades originales y reservar salidas nuevas. `final-input-plan-editorial-source-v3.json` es la referencia vigente de los argumentos completos.

### Restauración y comprobación de identidad

[REPRODUCE.txt](/tmp/sigma-framework-final-data/REPRODUCE.txt) documenta la restauración del freeze y el entorno en una sesión separada; el original anterior a la enmienda también está preservado en `analysis-freeze-v1/REPRODUCE-acquisition-original.txt`. Verificar los inventarios antes de instalar. Para el análisis, este comando sólo lee el paquete de custodia:

```bash
python3 - <<'PY'
import hashlib, json
from pathlib import Path
root = Path('/var/tmp/sigma-framework-final-analysis-freeze-v2')
manifest = root / 'analysis-manifest.json'
assert hashlib.sha256(manifest.read_bytes()).hexdigest() == '663eea7dafe7c56681fd54ae8e766b8adc5e77d051b5a3461231c429d1be53bb'
for name, expected in json.loads(manifest.read_bytes())['files'].items():
    assert hashlib.sha256((root / name).read_bytes()).hexdigest() == expected, name
print('509 archivos referenciados y manifiesto verificados')
PY
```

En una reproducción separada, después de restaurar/verificar la ruta absoluta del freeze y con un destino de entorno nuevo:

```bash
set -e
REPRO_FREEZE=/tmp/sigma-framework-final-data/freeze
REPRO_ENV=/tmp/sigma-framework-final-reproduction-venv
test ! -e "$REPRO_ENV"
/home/alfred/.local/bin/uv --cache-dir /tmp/sigma-uv-cache venv --python 3.13.18 "$REPRO_ENV"
/home/alfred/.local/bin/uv --cache-dir /tmp/sigma-uv-cache pip install --python "$REPRO_ENV/bin/python" --no-deps --requirement "$REPRO_FREEZE/installed-requirements.txt"
```

La falta de cache o índice impide restaurar esas dependencias; no autoriza a cambiar pins. **No ejecutar `freeze/preflight.py`: es el constructor que vuelve a escribir manifiesto e informe.** Se conserva su `preflight.json` original. La validación numérica V1 está conservada bajo `historical-validation-v1/`; la V2 añade únicamente las pruebas editoriales y la revisión independiente, sin repetir aquellas 59 pruebas ni reemplazar el entorno de adquisición activo.

`REPRODUCE.txt`, paso 4, usa ahora el plan V3 y las cinco entradas originales del cierre. La invocación preliminar fallida había usado una extracción tar sin Git. Para restaurar la fuente editorial V2 desde su copia verificada, sin instalar otra wheel y con un destino nuevo, se usa:

```bash
set -e
ANALYSIS_FREEZE=/var/tmp/sigma-framework-final-analysis-freeze-v2
ANALYSIS_SOURCE=/tmp/sigma-framework-final-data/analysis-source-git-v2
test ! -e "$ANALYSIS_SOURCE"
git clone --no-checkout "$ANALYSIS_FREEZE/source.bundle" "$ANALYSIS_SOURCE"
git -C "$ANALYSIS_SOURCE" sparse-checkout init --no-cone
git -C "$ANALYSIS_SOURCE" sparse-checkout set --no-cone '/*' '!/.github/'
git -C "$ANALYSIS_SOURCE" checkout --detach sigma-final-analysis-amendment-20261212-v2
python3 - "$ANALYSIS_SOURCE" "$ANALYSIS_FREEZE" <<'PY'
import hashlib, subprocess, sys
from pathlib import Path
root, freeze = map(Path, sys.argv[1:])
def git(*args):
    return subprocess.check_output(['git', '-C', str(root), *args], text=True)
assert hashlib.sha256((freeze / 'source.bundle').read_bytes()).hexdigest() == '32e4e539c70d8d4eb652deea46fb1789f34e299a0fe6f4c3eb1c0a0dd35e3d77'
assert git('rev-parse', 'HEAD').strip() == 'ad235425af6fae59c7ba287948482a38d60631eb'
assert git('rev-parse', 'sigma-final-analysis-amendment-20261212-v2^{commit}').strip() == git('rev-parse', 'HEAD').strip()
assert git('status', '--porcelain=v1', '--untracked-files=all') == ''
assert git('sparse-checkout', 'list').splitlines() == ['/*', '!/.github/']
assert not (root / '.github').exists()
assert hashlib.sha256((root / 'experiments/final_analysis.py').read_bytes()).hexdigest() == '57b80cf0f6c882f48ff8e72f2ccfbe334213c9dafc3cf9fc0e7f61b343ac4e93'
print('checkout Git limpio y fuente/tag/hash verificados')
PY
```

En la ejecución local ese checkout ya existe y fue verificado; no se vuelve a clonar encima. Una restauración usa un directorio nuevo. La extracción archivada y ambos manifiestos congelados permanecen intactos; el requisito Git es del binding de procedencia del ledger de claims, no un cambio de estimando.

### Auditorías sobre datos estables

El comando F3 siguiente exige los 88.864 casos y se aplica a una copia íntegra estable restaurada para reproducción, nunca al workspace que todavía escribe D1. Escribe su ledger/resumen en esa copia; no adquiere casos:

```bash
set -e
"$REPRO_ENV/bin/python" -I -m experiments.final_suite audit \
  --config "$REPRO_FREEZE/final-suite-config.json" \
  --workspace /tmp/sigma-framework-final-reproduction-acquisition \
  --manifest "$REPRO_FREEZE/execution-manifest.json"
```

La auditoría STAT ya está programada como paso posterior del supervisor. Su comando registrado, para una reproducción preparada y tras terminar la adquisición, es:

```bash
set -e
cd /tmp/sigma-framework-r15-work
/tmp/sigma-framework-r15-local-data/venvs/controller/bin/python -m scripts.run_r15_local audit \
  --workspace /tmp/sigma-framework-r15-local-data --campaign stat
```

Este comando no reemplaza los cuatro datasets internos originales ni autoriza a relanzar `run` indiscriminadamente. Errores, timeout, huérfanos e intentos incompletos requieren revisión conservando evidencia; los resultados adversos no se borran ni se cambian por nuevos resultados favorables.

### Integridad R15 e inferencia combinada, pendientes de los gates

Las variables siguientes corresponden a las rutas reales del plan final. La inferencia emplea el **venv original de adquisición** con la **fuente enmendada congelada**:

```bash
set -e
FINAL_PY=/tmp/sigma-framework-final-data/venv/bin/python
RECOVERY=/var/tmp/sigma-framework-final-recovery
R15_CONFIGS=/home/alfred/Documentos/python/sigma-framework-r15-local-data/recovery/runs/35558201523/10620158696-r15-internal-unlock-bundle/configs
STAT_DATA=/tmp/sigma-framework-r15-local-data/datasets/stat
ANALYSIS_SOURCE=/tmp/sigma-framework-final-data/analysis-source-git-v2
FINAL_FREEZE=/tmp/sigma-framework-final-data/freeze
SUITE_DATA=/tmp/sigma-framework-final-data/acquisition
R15_OUTPUT=/tmp/sigma-framework-final-data/r15-integrity-final-v1
ANALYSIS_OUTPUT=/tmp/sigma-framework-final-data/analysis-complete-v1
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 PYTHONHASHSEED=0 PYTHONUNBUFFERED=1
export MPLCONFIGDIR=/tmp/sigma-framework-final-reproduction-matplotlib
test ! -e "$R15_OUTPUT"
test ! -e "$ANALYSIS_OUTPUT"

"$FINAL_PY" -I -m experiments.r15_final_closure \
  --dataset "$RECOVERY/audited/wave1" \
  --dataset "$RECOVERY/audited/wave2" \
  --dataset "$RECOVERY/audited/wave3a" \
  --dataset "$RECOVERY/audited/amendment" \
  --dataset "$STAT_DATA" --configs "$R15_CONFIGS" \
  --output "$R15_OUTPUT" --report "$R15_OUTPUT/audit-report.json"

"$FINAL_PY" -I -c 'import runpy,sys; source=sys.argv.pop(1); raise SystemExit(runpy.run_path(source,run_name="experiments.final_analysis")["main"]())' \
  "$ANALYSIS_SOURCE/experiments/final_analysis.py" \
  --dataset "$RECOVERY/audited/wave1" \
  --dataset "$RECOVERY/audited/wave2" \
  --dataset "$RECOVERY/audited/wave3a" \
  --dataset "$RECOVERY/audited/amendment" \
  --dataset "$STAT_DATA" --configs "$R15_CONFIGS" \
  --source-root "$ANALYSIS_SOURCE" --suite-workspace "$SUITE_DATA" \
  --suite-config "$FINAL_FREEZE/final-suite-config.json" \
  --suite-manifest "$FINAL_FREEZE/execution-manifest.json" \
  --output "$ANALYSIS_OUTPUT"
```

La segunda orden no debe ejecutarse si falla el gate de integridad previo. Los outputs deben ser nuevos y separados de todos los inputs. En otra máquina se restauran primero los inputs y las rutas requeridas; no se ejecuta este bloque sobre una adquisición viva. No se invoca el análisis mediante `python -m experiments.final_analysis`, porque eso cargaría la versión de análisis del wheel de adquisición en lugar del archivo enmendado.

## Inferencia y revisión que aún faltan

La metodología de referencia es [final-analysis-methods.md](final-analysis-methods.md), con las decisiones posteriores a datos identificadas como tales. Se mantienen los endpoints y unidades, los grupos TMTO comparables, las exclusiones de stress de pendientes y la no estimabilidad cuando corresponde. Los p-valores no conservados no se reconstruyen ni se inventa una corrección global entre baterías; PARAM-02 conserva su resolución de 5.000 permutaciones. D1 conserva distancias por par/posición/rama y cobertura de trazas comunes, sin afirmar que se archivaron todos los estados nativos.

El [acta interna en curso](final-internal-review.md) registra la revisión posterior del preliminar por un agente distinto de sus autores: 18 muestras de las 17 familias históricas, 11 fases F3 cerradas, ocho STAT, tres celdas históricas completas de 512 réplicas contrastadas con cálculos independientes y 81 archivos de presentación regenerados idénticos byte a byte. El índice preliminar conserva su estado histórico de revisión pendiente; esta acta separada documenta las comprobaciones posteriores y la resolución operacional del fallo Git. No sustituye la revisión final de los datos combinados. Las gráficas que superponen condiciones al mismo ancho requieren las identidades de grupo de sus CSV y una explicación al incorporarlas al informe; F09 sólo contiene controles reducidos en este preliminar, sin D1.

Quedan pendientes terminar y custodiar STAT/D1, verificar los cinco datasets y el complemento, ejecutar el combinado, inspeccionar estimandos y resultados adversos, regenerar las versiones finales de las 15 figuras/9 tablas y el ledger de 20 claims con sus entradas completas, y actualizar el manuscrito con sus condiciones y límites. Las versiones preliminares recuperadas y su `evidence-index.json` se conservan con sus límites y procedencia. Un revisor interno diferente del autor debe comprobar muestras de cada familia, seeds, manifests, RunKeys, estimandos y gráficas regeneradas, y registrar defectos y resolución. Esa revisión final aún no se ha realizado.

La integridad R15 exige 145.088/145.088 RunKeys, 18 familias e identidad/alcance exactos. El veredicto de integridad, el cierre interno de los objetivos científicos y R16 externo son decisiones distintas. Ninguna de ellas se adelanta por haber completado un smoke, aprobado pruebas de software o recuperado los artefactos históricos.
