# SIGMA-PAPER — Plan único de consolidación, experimentación y publicación

**Fecha:** 2026-12-14. **Rama de trabajo:** paper/sigma.
**Estado:** diseño aprobado para implementar; ninguna adquisición nueva acreditada.
**Base preservada:** ca21474ec911922d5297ab68aade67c67fde85cd.
**Matriz normativa de diseño:** [experiments/plan.json](../experiments/plan.json).
**Especificación en consolidación:** [SIGMA.md](../specification/SIGMA.md).

## 1. Objetivo, precedencia y alcance

Entregar un artículo sobre la arquitectura de hashing vinculado a la entrada y realimentación histórica, su caracterización experimental y su coste, acompañado de una librería Python instalable, reproducible y limpia. El artículo, la API, el registro de suites y las figuras comparten nombres: Sigma-Wide, Sigma-Deep, Sigma-DeepVector. No niveles de seguridad ni nombres de versiones históricas en la exposición científica.

Ésta es la única cola activa en paper/sigma. El diseño cuantitativo de plan.json y los contratos de este documento prevalecen sobre los planes históricos; los protocolos históricos permanecen inmutables en sus commits y ramas. Los datos nuevos se adquieren bajo identidad independiente, sin incorporar observaciones de R15/SIGMA-FINAL a los estimadores nuevos. Las antiguas pruebas de conformidad, vectores y código válido son regresiones y componentes reutilizables, no nuevas muestras. Se mantiene la función byte-exacta de las tres suites activas, incluido wire, dominios y suite IDs. No se crea una nueva función por renombrar una API. Cualquier diferencia matemática requiere decisión explícita y nuevo diseño antes de medir.

No abrir otra serie de campañas. No merge masivo, no pérdida de código válido, no nuevos algoritmos oficiales, no producto, gateway, CAS, árboles de producto, SDK, port nativo, PoW, KDF ni firma como dependencias de cierre. No STAT exhaustivo ni obligación de retomar el supervisor detenido del ramal histórico. No Actions ni CI, no force push, no borrar ramas/tags, no modificar main. No publicación en PyPI, release ni merge a main sin autorización posterior. La revisión criptográfica externa y seguridad de producción no son claims del artículo.

Fuentes de procedencia: la rama científica a fecha del corte contiene 71 archivos sigma idénticos al freeze 80214afde29b3596af83265e18c1e2926e14dd2f; 69/71 idénticos a la rama de producto 23583ebb414caa3a954d7ca879d4d6d21054665a (diferencias en v3.py/version.py; producto añade 36 archivos). No se requiere recuperar el producto para esta investigación. Las 23 ramas previas se preservan. El checkpoint histórico ca21474 registra 143.552 observaciones internas auditadas, 88.864 complementarias adquiridas y STAT parcial; no equivalen a evidencia del diseño nuevo. Mantener sus fuentes y custodia externa; no reactivar adquisiciones históricas.

## 2. Arquitectura y nombres públicos

| Suite | API | CLI | ID wire | Estado | Historia | Ramas/fold |
|---|---|---|---|---|---|---|
| Sigma-Wide | Suite.WIDE | wide | 0x0321 | 512 bits | 512 bits | 1, no fold |
| Sigma-Deep | Suite.DEEP | deep | 0x0323 | 512 bits | 512 bits | 4, SHA-512 fold |
| Sigma-DeepVector | Suite.DEEP_VECTOR | deep-vector | 0x0324 | 2048 bits | 512 bits | 4, concatenación |

Todas conservan SHA-512, SHA3-512, BLAKE2b-512 y SHAKE256-512 para ancla/joint, SHA3-512 para historia, SHA-512 estado escalar; t derivado en [2,32], k en [2,4], layout history-adaptive. Se fija esta familia para el artículo, no se afirma optimalidad de los rangos. Auditoría explícita es evidencia (ID 0x0302), no suite hash. Los perfiles anteriores pueden conservarse en commits congelados y ser consultados como antecedentes; no exponerlos como suites oficiales. Las ablaciones experimentales no son suites públicas.

El flujo es especificación -> núcleo -> API -> experimentos -> análisis -> figuras/tablas -> artículo. sigma jamás depende de experiments; report jamás adquiere datos. Las opciones de ejecución no forman parte de la función. Cada componente matemático tiene una implementación común.

Árbol objetivo (los movimientos físicos dependen de cierre de importaciones, sin duplicar implementación):

```text
sigma/                     # paquete normal
  __init__.py api.py cli.py instrumentation.py
  spec/ suites/ crypto/ binding/ layout/ rounds/ outputs/ sources/ backends/
reference/sigma_reference.py
specification/SIGMA.md
specification/SECURITY-ANALYSIS.md
specification/test-vectors/
experiments/
  plan.json seeds.py reduced.py conformity.py trajectory.py windows.py
  dependency.py adaptivity.py performance.py statistics.py figures.py runner.py
tests/{unit,property,differential,integration,vectors}/
paper/manuscript.md
paper/references.bib
paper/{figures,tables,supplementary}/
scripts/{validate_project,release_artifacts}.py
README.md SECURITY.md LICENSE pyproject.toml MANIFEST.in
```

## 3. S1 — Especificación, conservación y limpieza del núcleo

### S1.1 Especificación y teoría

Consolidar SIGMA.md como autoridad única, actualmente borrador de trabajo. Verificar cada campo contra descriptor, codecs, reference independiente y corpus congelado; no introducir el wire uniforme alternativo propuesto en conversaciones previas. Mantener exactamente los magic/format version de los records y transcripts, identificadores, anchuras, orden y límites. Las denominaciones técnicas de wire no forman parte de los nombres del artículo.

Apartados normativos: bytes y registros, suite/contexto, primitivas, binding (A,kappa,Lambda,J), derivación t/k, layout init, H0 e historia estricta, binding efectivo, layout de ronda, inicialización, Wide/Deep/DeepVector, ventana, header/evidencia, verificación, I/O y backends, corpus. Especificar todos los bytes, incluido índice de rama 0..3, uso del estado anterior en ambos successors y los dos niveles de framing y dominios. Congelar equivalencia con la implementación fuente antes de optimizar.

SECURITY-ANALYSIS.md consolida y revisa M1–M10 (fuente: specification/security-analysis-v3-r13.md y especificación). M1 canonicalidad por contratos de codec; M2 H_i determinista del prefijo estricto, no S_i; M3 frames distintos cuando difiere binding efectivo o estado; M4 igualdad completa de Z=(H,S) con C,P,i iguales implica igualdad futura; M5 coincidencia escalar fresca y separada bajo RO 2^-n; M6 evento conjunto de coincidencias y consultas frescas/separadas acotado 2^(-kn) por condicionamiento sucesivo respecto del pasado, añadir probabilidad de BadFresh/BadSep y error de instancia, no condicionar sobre eventos futuros y suponer independencia; M7 conservación vectorial y fold (una función no separa entradas ya iguales), reducciones condicionadas; M8 digest completo igual implica header/contexto y anclas iguales, colisión de cada componente sobre mensajes distintos con C fijo; M9 rechazo sin sesgo bajo XOF ideal y selección entre bindings; M10 equivalencia de fuentes y backend (prueba del contrato, conformidad, no un supuesto sobre implementaciones arbitrarias).

Separar juegos de colisión, preimagen, segunda preimagen, ventana y digest completo, presupuestos y dependencia de P/H/S. No sumar bits de estado/historia/ramas; la igualdad del estado visible no basta para coalescencia, tampoco garantiza divergencia. El estado oculto genérico, combinadores por concatenación, XOF, multicolisiones y estructuras iterativas son antecedentes: verificar bibliografía primaria y delimitar originalidad antes de cerrar introducción. No afirmar nuevos niveles de seguridad, secuencialidad, memory-hardness, constant-time o seguridad de producción. Artículo centrado en arquitectura, caracterización y coste.

### S1.2 Inventario de conservación y migración

Base exacta: ca21474ec911922d5297ab68aade67c67fde85cd. Registrar por archivo fuente, destino, tratamiento, contrato, pruebas y justificación de sustitución. La tabla siguiente es la ruta inicial, no una afirmación de que la migración ya se ha ejecutado. Antes de retirar un módulo comprobar cierre de imports y fixtures, incluyendo init de subpaquetes, reexports y tests. Conservar código útil mediante movimientos/extracción directa, no reimplementar por razones estéticas.

| Origen | Destino lógico | Acción/contrato |
|---|---|---|
| sigma/crypto/primitives.py | crypto/primitives.py | conservar HashAccumulator, ShakeReader, domain-tag y cuatro primitivas |
| sigma/spec/encoding.py | spec/encoding.py | conservar DecodeError, enteros, TLV; separar utilidades compartidas |
| sigma/spec/codec_v3.py | spec/codec.py | renombrar y conservar bytes, límites y validación de prefijos |
| sigma/spec/transcript.py | spec/transcript.py | conservar TranscriptWriter y framing de fuentes grandes |
| sigma/spec/context_v3.py | spec/context.py | conservar 23 campos, descriptor y validación, exponer tres suites activas |
| sigma/spec/ids.py, ids_v3.py | spec/ids.py | fusionar sólo identificadores necesarios, preservar valores wire |
| sigma/suites/registry_v3.py | suites/registry.py | mantener descriptores activos exactos; un registro para API y artículo |
| sigma/binding/prepare.py | binding/prepare.py | conservar preparación por replay/fanout y detección de fuente mutable |
| sigma/binding/types.py | binding/types.py | conservar tipos, parámetros, header y ventana |
| sigma/binding/history.py | binding/history.py | conservar H0, step y RoundBinding |
| sigma/binding/parameters.py | binding/parameters.py | conservar muestreo por rechazo |
| sigma/layout/history.py, schedule.py, types.py | layout/ | conservar layout adaptativo y plan INIT, retirar sólo código muerto |
| sigma/rounds/history_framing_v3.py | rounds/framing.py | conservar frames y orden de ramas |
| sigma/rounds/framing_v3.py | rounds/framing.py | extraer InitFrame y validaciones compartidas |
| sigma/rounds/history_v3.py | rounds/trajectory.py | conservar las tres evaluaciones comunes y validadores |
| sigma/rounds/evaluate_v3.py | rounds/evaluate.py | despacho de las tres suites oficiales; controles fuera de API |
| sigma/rounds/backends_v3.py, control_v3.py | backends/ y rounds/control.py | conservar serial/threads/procesos y cancelación |
| sigma/outputs/digest_v3.py | outputs/digest.py | conservar digest, audit envelope, validación estructural y completa |
| sigma/sources/canonical.py, file_snapshot.py | sources/ | conservar bytes, archivo estable, spool, mmap, incremental y coherencia |
| sigma/io_v3.py, incremental_v3.py | API y sources/ | conservar operaciones y límites; sin reimplementar spool |
| sigma/instrumentation.py | instrumentation.py | conservar capture útil, añadir contadores ligeros sin retener bytes |
| sigma/validation.py, policy.py | según dependencias | conservar validaciones/límites que realmente consume núcleo |
| reference/independent_v3.py | reference/sigma_reference.py | stdlib-only, nunca importar sigma; conservar cálculos independientes |
| sigma/v2.py, v3.py, presets.py, version.py, cli_v2.py y antiguos perfiles | API/archivo histórico | extraer utilidades necesarias; retirar facades antiguos sólo con paridad y cierre |
| sigma/anchors/*, backends anteriores, rounds no históricos, outputs antiguos | archivo histórico | retirar de distribución sólo al verificar que no hay imports requeridos |
| sigma/applications/*, carriles productivos | ramas anteriores | no migrar, no desarrollar |

No unir algoritmos matemáticamente distintos por compartir nombre. El cambio de importación se puede hacer por etapas con adaptadores transitorios dentro de la rama; no mantener dos implementaciones activas de la misma función. En cierre no hay dependencia de módulos históricos ni API experimental en sigma. Las pruebas diferenciales/propiedad existentes pertinentes se trasladan con sus contratos, especialmente test_v3_history_feedback, test_v3_history_negative, test_independent_v3_history, test_v3_r125_vectors, test_v3_io, test_v3_layout, test_v3_parameters, test_v3_sources_binding, test_v3_framing, test_v3_digest, test_v3_primitives_transcript y test_instrumentation. No trasladar asserts de nomenclatura, campañas o producto como obligaciones científicas.

### S1.3 API, ejecución y rendimiento sin duplicación

API objetivo: Suite.WIDE/DEEP/DEEP_VECTOR; Context.for_suite(suite, salt=b"", challenge=b"", application_context=b""); hash_bytes(message,context), hash_file(path,context), hash_reader(reader,context), Hasher(context).update/checkpoint/finalize/close, evaluate, verify_structure, verify(message,digest,expected_context=...), Digest.to_bytes/from_bytes. Tipos públicos inmutables y validación estricta. Verificar el contexto esperado (y suite) antes de recomputar; inspect/verify_structure no autentican. Checkpoint es provisional, no prometer streaming de memoria constante ni una prueba de ejecución pasada. Reutilizar backends, evitar construcción de pool por trabajo pequeño cuando sea razonable; preservar semantics de cancelación, límites y fuente estable.

Medir y corregir sólo ineficiencias reales: lecturas redundantes, materializaciones evitables, traza completa innecesaria en camino normal, layout, coordinación, retención de bytes instrumentados. Separar observador de trazas para investigación y modo normal que retiene únicamente la ventana cuando posible. Contar primitivas reales por algoritmo/dominio y bytes procesados incluyendo streaming y workers, no estimar llamadas por factor ni almacenar mensajes gigantes. Pruebas contra referencia y corpus para cada modificación. No reclamar aceleración sin medición.

### S1.4 Gate

- Especificación y análisis matemático revisados, contratos wire y IDs intactos.
- Paridad byte a byte con corpus activo congelado y referencia independiente en las tres suites; comprobar intermediarios, errores/negativos, fuente mutable, cancelación, memoria y backends. Regresiones antiguas pertinentes conservadas.
- API/CLI limpias y prueba de instalación aislada; no dependencias de experimentos o producto. No Actions.
- Revisor distinto del autor contrasta migración archivo por archivo y obliga a corregir defectos. No adquisición hasta cierre S1 y S2.

## 4. S2 — Implementación del protocolo experimental

### S2.1 Aprovechar lo que ya funciona

Extraer funciones y tests concretos, no importar ejecutores históricos en runtime:

| Fuente (base preservada) | Aprovechar | Destino |
|---|---|---|
| experiments/final_suite.py (2379 líneas) | _distance, generación de inputs/chunks, trazas, _benchmark, _run_isolated, _sample_tree, binding de entorno, controles y validación de casos; eliminar dispatch de 12 suites y selecciones antiguas | dependency.py, performance.py, seeds.py, runner.py |
| experiments/final_analysis.py (2468 líneas) | differential_analysis, performance_analysis, intervalos y ratios, CSV/JSON y render de figuras donde sean correctos; no usar r15_load ni figuras antiguas como autoridad | statistics.py, figures.py |
| experiments/r15_estimators.py | CP, cero eventos, KM, RMST, bootstrap, paired ratio, Holm, Pareto; conservar tests y corregir problemas conocidos de draws no estimables si aplica | statistics.py |
| experiments/r15_data.py y common.py | escritura atómica, hash, canonical_json, derivación de seeds y límites | runner.py, seeds.py |
| experiments/history_reduced.py | contratos de transición/intervención; no reutilizar oráculo como evidencia concreta | reduced.py |
| experiments/exp10_memory.py | medición RSS con unidades correctas y aislamiento | performance.py |
| scripts/validate_project.py, release_artifacts.py | checks/build/instalación aislada, hashing artefactos | scripts existentes adaptados |

Desarrollo nuevo: motor concreto truncado, HiddenState, enumeración y clases de coincidencia, ancla+ventana vs ancla+XOF, intervención causal y fold de igual anchura, binomial de bloques, TOST, supervivencia finita, figuras de artículo. Las pruebas sintéticas contrastan estimadores con SciPy/cálculo exacto y fixtures independientes (cero, ties, ausentes, errores, censurados, efectos contrarios, equivalencia/no-equivalencia).

### S2.2 Semillas, identidad, almacenamiento y runner

PlanHash sobre representación canónica del plan congelado; manifiesto de fuentes, commit, wheel o source hash, lock, entorno y semillas completas. RunKey=(PlanHash,battery,cell,block). El set esperado se expande a partir del JSON; los datos históricos nunca se agregan. Semillas de 256 bits, independientes por bloque según fuente registrada; separar namespaces pilot y confirmatory. Derivar contexto de 32 bytes, entradas, selección de bits, permutaciones y orden temporal con SHAKE256 y campos length-delimited. Usar muestreo por rechazo para índices. No incluir RunKey/replicate/candidate en transiciones posteriores a init que falsee la coalescencia. Dentro del bloque los tratamientos comparten entradas/contexto/perturbaciones. Registrar y congelar seeds antes de adquisición.

W/D4/T se almacenan en arrays compactos tipados por bloque; conservar índices, P/A/J, estados e historias reducidos suficientes para recalcular clases/ventanas, diferencias y exposición. Guardar metadata, shapes/dtypes/byteorder, hashes, cobertura exacta, resultados adversos. No un archivo por candidato, no duplicar los mismos arrays por cada k o figura. Los registros completos grandes de conformidad pueden conservar recipes y hashes de transcripts streaming verificables más objetos pequeños exactos, sin retener varias copias gigantes. Los datos finales de D1 incluyen estados e historia/ramas necesarios para recalcular distancias, no sólo los valores agregados. Timing de P no usa captura de trazas pesadas.

Estados: completed, no-match, censored, timeout, error, not-applicable según contrato. Un no-match válido no es un error; timeout no es ausencia de coincidencias. Missing/invalid no permite descartar bloques para alcanzar significación. Atomic block writes + receipt + hashes; al reanudar validar bloque existente y manifest, conservar intentos fallidos y usar límites acumulados, no repetir ciencia válida.

Runner único: pilot / check / acquire / report. report sólo consume datos, nunca adquiere. check valida plan expandido, fuentes, fixtures, hashes, recursos y ausencia de Action workflows; acquire rechaza antes del piloto/check; soporta reanudación exacta y límite de dispatch. El registro de revisión no es una infraestructura nueva.

### S2.3 Modelo reducido común (contrato preciso)

Es un modelo experimental de primitivas concretas truncadas, no un oráculo programado para reproducir los resultados ni una suite pública. Usar dominios separados ASCII y longitud explícita para cada campo: E(d;fields)=u16be(len(d))||ASCII(d)||u16be(#fields)||concat(u64be(len(x))||x). Los dominios del modelo (sigma-reduced/init, anchor, joint, fixed-binding, history-seed, visible-round, history-step, hidden-round, direct-xof, etc.) nunca se mezclan con el wire público. Un entero de n bits es el prefijo MSB de la salida interpretado como entero, almacenado ube de ceil(n/8), bits altos no utilizados a cero. Incluir n,h,pbits (u16be) y round index (u64be) donde corresponda. C es exactamente 32 bytes. El candidato es u16be(x), x=0..4095. P fijo de 16 bits se deriva del contexto en un dominio separado; P derivado concatena A=trunc4(SHA512(E(anchor;C,x))) y J=trunc12(SHA3-512(E(joint;C,x,A))) para W; ambos se comparten entre dinámicas y n,k. En T2 P es el entero enumerado de 8 bits.

Init común S0=trunc_n(SHA512(E(init;C,widths,P,x))), H0=trunc_h(SHA3-512(E(history-seed;C,widths,P))). HistoryFeedback: S'=trunc_n(SHA512(E(visible-round;C,widths,i,P,S,H))); H'=trunc_h(SHA3-512(E(history-step;C,widths,i,P,S,H))). BindingOnly usa el mismo frame visible con H=0 y no calcula history step. HashChain ignora P (campo constante cero) y H; el contexto e índice siguen fijos en la comparación. HiddenState usa Z=(H,S) de igual tamaño total, el mismo init visible/oculto, una sola extracción n+h bits de SHAKE256 sobre E(hidden-round;C,widths,i,P,Z), de la que se conservan una parte de n bits visible y una parte h bits oculta (definir split explícito: primeros n bits S', restantes h bits H', representar como par). Su primitiva/organización difiere, es control de capacidad no de coste idéntico. En T1 fijar S por contexto, enumerar H (intervenciones no necesariamente alcanzables), P fijo, i=2. T2 variar P con S,H fijos. En W utilizar init y sucesores a partir de candidatos; mismo P y C por par, t=2, fixed layout (ordered typed frame), h=n. Cada fila calcula S0..S_(t+kmax-1); k se extrae de esa misma traza; no cambiar init/frames con k. XOF directo = trunc16(SHAKE256(E(direct-xof;C,x))); prefijos 4/8/12/16. Para A+XOF usar exactamente A del binding derivado. No insertar un nonce nuevo en cada ronda para distinguir historias artificialmente. El modelo no representa header completo, todos los campos públicos salvo A se fijan en comparación de W. La implementación deberá probar exactitud de truncamiento y dominios, determinismo, coalescencia con estado completo y P igual, separación de frames cuando difiere H, invariancia a k extraído y contadores.

Registrar en la especificación de implementación los tags/dominios exactos y el orden de widths (n,h,pbits) y concatenaciones; no cambiar la función de referencia después de adquirir. La fuente de números aleatorios para contexto/inputs y la implementación reducida son diferentes.

### S2.4 Matrices científicas cerradas (plan.json)

Todos los números son nominales, antes de piloto; no autorizan ampliar adquisiciones.

**C — Conformity:** tamaños exactos 0,1,71,72,73,127,128,129,135,136,137,4095,4096,4097,1048575,1048576,1048577 B. 3 suites × 17 tamaños × 2 inputs/contextos =102 vectores de referencia. Para casos de vector: elegir dos entradas deterministas (bytes de SHAKE256 de seed pública, y patrón alternante/contador con padding correcto), dos contextos independientes predeterminados; no seleccionar por resultados. Seis rutas por vector (bytes serial, archivo estable, reader 4KiB y 64KiB, incremental 4KiB y 1MiB)=612. Los primeros 11 tamaños × 3 suites ×2 contextos, fragmentación byte a byte =66. Deep/DeepVector × 17 tamaños × primer contexto × threads2/4, procesos2/4 =136. Total principal 814 y referencia 102. Fronteras de primitivas comprobar también sobre transcripts, no confundir tamaño mensaje con bloque interno. C3 16 alteraciones/suite=48: magic, version, suite, campo desconocido, campo omitido, duplicado, orden incorrecto, truncado, trailing, longitud excesiva, anchura de estado, contador de ventana, contexto esperado distinto, mensaje distinto, estado cambiado de igual anchura, ancla/header alterados. Primeras 12 según contrato estructural, últimas 4 verificación completa/expected_context, sin afirmar que todo cambio sintácticamente válido es inválido. 6 parsers (contexto,binding,historia,plan layout,ventana,digest) × 8 clases (truncate,extend,identifier,field-count,length,duplicate/order,value,boundary) × 256 mutaciones=12.288. Aceptación: conformidad exacta, semántica y rechazos según contrato; no tratar mutaciones como evidencia de seguridad. Pruebas de recursos/cancelación y repetición de finalización adicionales son unitarias.

**T — Trajectory:** T1 40 contextos, n=8, h=6,8,10, i=2, P16 fijo y layout fijo; enumerar 64/256/1024 historias. BindingOnly una evaluación por h/contexto, HistoryFeedback y HiddenState todas las historias: 40[2(64+256+1024)+3]=107.640 transiciones. T2 n=h=8, i=2, enumerar 256 bindings 8bit, H y S fijos, 40 contextos, HashChain una vez, BindingOnly/HistoryFeedback 256 cada uno=20.520. Total 128.160. Coincidencias visibles y completas, conteos de clases, tamaño de imagen, multiplicidades y tasas. No confundir estados intervenidos con trayectorias alcanzables; derivar cruces alcanzables de W agrupando por P,S e índice, con historias distintas, cobertura de exposiciones y estado completo comparado. Cruces de contextos o bindings distintos etiquetados aparte; no igualdad completa si P distinto. No reejecutar W para extraer cruces: computar conteos por intersección de clases.

**W — Window:** 40 contextos × 4096 candidatos × 15 configuraciones=2.457.600 trazas. Fixed n=4,k=1..4 (5 transiciones), n=8,k=1,2 (3), n=16,k=1 (2). Derived n=4 y 8 con los mismos k. En cada fila tres dinámicas BindingOnly, HistoryFeedback, HiddenState, h=n, t=2. 8.847.360 transiciones lógicas y como máximo 11.796.480 invocaciones primitivas de transición (una, dos, una según dinámica), aparte de init, preparación y XOF. Memoización de frames idénticos válida para adquirir tablas; registrar por separado coste lógico y físico y no usar el coste cacheado para afirmar coste online. 163.840 DirectXOF, prefijos 4,8,12,16. Comparaciones de igual longitud W(4,2) vs W(8,1) vs XOF8; W(4,4) vs W(8,2) vs W(16,1) vs XOF16; no comparar celdas que no existen. En binding derivado, A (4 bits), (A,W) y (A,XOF_L) con (n,k)=(4,1),(4,2),(4,3),(8,1); demás campos públicos fijos. Exactos: C(f)=sum_y m_y(m_y-1)/2, p=C/binom(4096,2), imagen, clases, multiplicidad, únicos, alternativas de segunda preimagen, refinamiento por k, ganancia sobre A. log2(p_k/p_(k+1)) sólo si resoluble, cero conteos explícitos, no pseudoconteos. Inferencia entre contextos, no por par. 16 permutaciones por contexto, compartidas entre tratamientos, 13 series: 4 para fixed 4×4, 4 para fixed 8×2 (tres dinámicas y XOF cada grupo), 3 para derived A+4×3, A sola y A+XOF12. 8.320 búsquedas sobre tablas, stop primer match o 4096. Las dos series de XOF16 usan el mismo array; si sus permutaciones coinciden son observaciones derivadas duplicadas de referencia, no dos fuentes independientes. Segunda preimagen uniforme sin reemplazo, objetivo con multiplicidad m: S(q|m)=binom(N-m,q)/binom(N-1,q), q=0..N-1, peso m/N por clase; cero numerador si q>N-m. Coste de candidatos y memoria de búsqueda, no coste criptográfico medido de ataque real. Sin conclusiones de extrapolación a anchuras completas.

**D — Dependency:** D1 128B uniforme 400 pares; 128B estructurado, 8192B uniforme, 8192B estructurado 100 pares cada uno. Entradas compartidas entre 3 Sigma, SHA512 y SHAKE256-512, invertir un bit muestreado uniformemente. Estructurado: 16B pseudorandom + u64be(counter) + relleno AA55 alternante. 700 unidades de entrada, 3500 pares evaluados por algoritmo, 7000 evaluaciones (4200 Sigma,2800 estándares). Endpoint común: primeros 512 bits del primer estado público, 512 bits raw de estándar, nunca encabezados. D2 extraer trazas, H, ramas, estado, índices absolutos; no comparar índices distintos como si iguales, publicar cobertura, diferencias de t,k, comparaciones posicionales separadas. D3 primeras 40 entradas izquierdas preseleccionadas de DeepVector celda principal D1, estado index2, conservar P,H,C; 4 intervenciones de un bit (posición determinada antes de observar efectos) + base en cada uno de VectorCoupled y ComponentOnly, 40×2×5=400 transiciones. ComponentOnly consume sólo su componente y metadata común, misma primitiva por rama y framing de control explícito; nunca pasar el vector completo ocultamente por binding/historia variables. D4 40 contextos ×4096 frames=163840 vectores base, cuatro primitivas concretas en ramas 4bit (no asumir independencia), escenarios Healthy, ConstantBranch (primera cero), CorrelatedBranches (replicar primera), tres representaciones ScalarFold4, VectorOutput16, WideFold16 (un SHA512 por escenario, truncar prefijos para ambos folds). 491520 frame-escenarios, 1474560 resultados derivados, 1146880 invocaciones máximas =7 por base. Fold constante control negativo determinista sin adquisición adicional. Medir clases y C(WideFold)-C(VectorOutput), no atribuir a salida larga seguridad aditiva.

**A — Adaptivity:** A1 3 suites ×40 contextos ×40 mensajes de 128B=4800 preparaciones, registrar 93 conteos conjuntos; r=t+k-1; estratos r<=6/r>=32 contienen 9/93 cada uno en ideal. A2 compartir A1, primer candidato barato en cada bloque; comparar primero sin selección. Hasta 240 continuaciones completas, no contar preparación dos veces; coste screening de todos los examinados, sin candidato =censored y coste retenido; ratio exitoso condicionado más cobertura. Los tiempos A1/A2 en host exclusivo. A3 40 contextos × bases1/3B ×256 historias ×3 (Fixed, ValuesOnly, Adaptive)=61440; bases64/256B ×2 historias ×40 ×3=480; total61920. Fixed historia/posiciones constantes; ValuesOnly historia variable posiciones fijas; Adaptive mismos valores y posiciones adaptadas. Diversidad de planes y frames, colisión layout no equivale colisión frame. Tiempo en P4.

**P — Performance:** comparar tres Sigma y SHA512/SHA3-512/BLAKE2b-512/SHAKE256-512. Usar bloques de inputs compartidos, orden aleatorio congelado, procesos independientes, dos warmups fuera de observaciones; lotes 100ms, 1..8192 iteraciones calibradas en piloto y fijadas; archivos grandes una operación. Registrar tiempo ns, CPU de proceso y workers, throughput MiB/s, bytes salida y recursos; tiempos no instrumentados separados.
| ID | Factores cerrados | Observaciones |
|---|---|---:|
| P1 | 7 × 128B/8KiB/1MiB/64MiB ×20 | 560 |
| P2 | 3 ×128B/8KiB/1MiB ×20, SHAKE256 de igual ventana bruta | 180 |
| P3 | 3 ×128B/1MiB ×20 ×4 controles | 480 |
| P4 | 3 ×8KiB ×6 (t,k) ×20 + 3 ×2 ablaciones ×20 | 480 |
| P5 | 3 Sigma+SHA512 ×256KiB/16MiB/256MiB ×5, proceso aislado | 60 |
| P6 | 3 ×256KiB/16MiB ×4KiB/1MiB chunks ×5 | 60 |
| P7 | 3 ×8KiB/1MiB ×estructura/full ×20 | 240 |
| P8 | Deep/DeepVector ×128B/1MiB ×serial/thread2/thread4/process2/process4 ×20 | 400 |
| Total | | 2460 |

P2 usa misma entrada e información de contexto de forma explícita, no igualar longitud de envelope a bits de seguridad. P3 AnchorOnly, PersistentOnly, IteratedHash-Calls, IteratedHash-Time; usar evaluación P1 del mismo bloque. Igualar llamadas no bytes; registrar ambos. IteratedHash-Time calibrar regla fija en piloto antes de datos, no ajustar para favorecer resultado. P1 incluye 240 pasadas separadas de instrumentación de Sigma (3×4×20), tiempos por fase A, J/longitud, parámetros, init, rondas (historia/layout/ramas/fold), serialización, sin doble conteo; diferenciar contador y overhead instrumentado. P4 r=t+k-1=5,13,33; k2 -> t4,12,32; k4 -> t2,10,30. HistoryAdaptive principal. r13,k2,t12 añadir BindingFixed e HistoryFixed; los mismos inputs y condiciones, quitar sólo actualización de historia/adaptación. Parámetros forzados son modo investigación, no digest oficial. P5/P6 spool RAM1MiB y techo de almacenamiento preflight; RSS agregado y proceso por separado, spool máximo, bytes leídos, cache documentada; cinco repeticiones descriptivas. P7 usar digest preparado P1 en mismos input/bloques; estructura no autentica; coste relativo de full. P8 incluir overhead real de creación de ejecutor, medir speedup y eficiencia con resultados idénticos; N/A sólo bajo regla previa si host no soporta modo; no equiparar tiempo CPU y wall. P5 no afirmar cold-cache. P1,P2,P3,P7 comparten entradas y bloques donde correspondan. No crear un runner por celda.

### S2.5 Estadística confirmatoria e incertidumbre

Nueve contrastes, FWER 0.05, Holm sobre los nueve p-valores (no estrechar familia por resultados); IC ordinarios95%, límite unilateral99% de eventos raros donde exista unidad Bernoulli independiente. Bootstrap agrupado10000 por contexto/mensaje/base state/benchmark block, no por pares derivados, bits, rondas o candidatos. CP para proporciones independientes; incertidumbre de p_coll entre contextos (p_coll es exacto para dominio/contexto finito). KM/RMST cuando haya censura, horizonte común predefinido y sin reemplazar mediana no estimable por cap. Segunda preimagen finita cálculo exacto. Los contrastes secundarios descriptivos y pointwise; no promover post hoc.

H1–H6 exacto binomial unilateral n=40, H0:q<=0.5, efecto de diseño q=0.8. Bonferroni conservador alpha=0.05/9=0.005555..., rechazo desde29/40: p=0.003213288047845708, potencia0.9124947640779942. Criterio favorable exacto (usar enteros, comparar productos, no ratios redondeados):
- H1 T1 n=h=8: C_binding>0 y 2*C_history<=C_binding.
- H2 mismo T1: C_history y C_hidden >0, ambos no superan 2× al otro. Esto es consistencia por contexto dentro de margen, no equivalencia de funciones.
- H3 W fixed n=h=8,k2: C_binding>0 y 2*C_history<=C_binding.
- H4 W derived HistoryFeedback n4,k2: C_A>0 y 2*C_AW<=C_A; cuantifica refinamiento no creciente, no novedad de concatenar.
- H5 W derived HistoryFeedback n4,k3: C_AXOF>0 y C_AW<2*C_AXOF (strict, como último diseño).
- H6 D3 VectorCoupled: media de las 12 distancias fuera de diagonal >0.25 (sum changed bits>1536, 12×512/4). Unidad base-state.
Bloques completos sin resolución de ratio son no favorables y se informan aparte. Un bloque inválido/faltante hace no disponible el contraste principal; registrar p=1 para mantener familia en ajuste sin interpretarlo como evidencia nula. Emparejamientos exactos, no sustituir por observaciones seleccionadas. La significación de estos tests es para q sobre distribución de contextos definida, no sobre independencia criptográfica universal.

H7–H9 D1 principal (128B uniforme, 400 mensajes independientes): diferencias paired changed_bits(Sigma)-changed_bits(SHAKE256-512) por mensaje, TOST (-4,+4) bits, p=max(p_left,p_right). Potencia normal con verdadero delta=0, sd=18 bits, n=400 y alpha=0.05/9, t con df399: 0.940876003238438. Si varianza cero tratar caso determinista dentro/fuera de margen estricto con convención validada; no dividir por cero. Declarar límites del modelo normal/variabilidad real, bootstrap de robustez descriptivo. No significación garantizada. Resultado contrario o inconcluso válido. No usar estos márgenes como bits de seguridad.

Fijar reglas de tiempos antes de pilot: 20 bloques principales dan semiancho ~log(1.10) bajo sd log-ratio0.20 y t19; si no se cumple, reportar IC logrado sin extender. 5 réplicas memoria/streaming descriptivas. Revisión independiente de todos los contratos y 9 tests con fixtures, incluidas correcciones de multiplicidad, degenerate counts, igualdad exacta de cobertura y datos no estimables.

### S2.6 Gate

Plan expandido exacto, identificadores únicos, matriz y conteos reconciliados (script checker), los seis ejecutores y estimadores probados sobre datos sintéticos/piloto de desarrollo, figuras reproducibles sin adquisición, dependencia de sigma unidireccional, no dependencia de datos/configs antiguos, revisión adversaria manual con acta de defectos. No publicar datos como confirmatorios en esta fase.

## 5. S3 — Adquisición, límites y evidencia

Límites CPU acumulada minutos: pilot20,C15,T15,W120,D90,A25,P160,report35 =480. Límite adicional reloj240 minutos total, 4 workers máx., evidencia retenida 2GiB. Scratch separado, propuesta 2GiB y un input grande a la vez; verificar capacidad real antes del piloto. CPU incluir hijos, supervisor, serialización, medición, warmups y análisis, no reset al reanudar. Si el host tiene menos recursos, no inventar speedup. P y A1/A2 temporales sin competencia de otras baterías; P8 los trabajadores forman parte del mismo benchmark. D3 consume D1; A2 consume A1; W7 consume W, D2 consume D1. Orden: pilot/check -> C -> T/W/D/A no temporales respetando dependencias -> ventana exclusiva A1/A2 y P -> audit/report. C de desarrollo/regresión S1 no se confunde con adquisición C normativa nueva.

Pilot no confirmatorio: T2 contextos todas condiciones; W2 contextos×256 candidatos todas condiciones; D1 16 pares/algoritmo; A1 40 preparaciones/suite; P1 3 bloques/celda; P5 1 archivo 256MiB/construcción; P8 1 bloque con todos backends; report fixtures. Incluir pilotos cortos de componentes no cubiertos (D3/D4/A3/P2–P4/P6/P7, instrumentation, permutaciones/estadística) dentro del mismo techo20min sin consumir seeds confirmatorias; no ampliar piloto si no cabe. Proyectar peor caso por número de operaciones y coste medido (no asumir linealidad de cache, I/O y bootstrap), dejar 25% de margen por fase y global. Verificar scratch y tiempo de workers con mediciones. Si no cabe, corregir ineficiencias sin cambiar diseño; si sigue sin caber, informar bloque y detenerlo antes de adquirir, decisión explícita del usuario antes de cualquier rediseño. No relanzar STAT antiguo ni ampliar presupuesto automáticamente. Límite de dispatch estricto, cancelación ordenada de casos al alcanzar techo, preservar estados terminales. Confirmatory seeds y lotes calibrados se congelan antes de datos, no seleccionarlos retrospectivamente.

Salida results/{manifest.json,acquisition-status.json,C,T,W,D,A,P,analysis/{hypotheses.json,estimands.json,coverage.json,limitations.json},figures,tables,evidence-index.json}; almacenar raw arrays/receipts/logs externamente con hashes, manifests compactos y resultados de artículo publicados. Auditoría set exacto de IDs, no sólo contar archivos; preservar negativos, cero eventos, errores, censuras, N/A y faltantes. Revisión independiente de muestras, identidad, regeneración de figuras y estimandos; no repetir adquisiciones válidas.

Gate S3: resultados válidos de las seis baterías según diseño, cobertura/recursos/identidades verificados, hipótesis ajustadas con status y limitaciones, figuras/tablas. Si un bloque no cabe o falla, informe parcial explícito, no PASS de adquisición ni supuesto resultado negativo. El artículo puede delimitar alcance si se autoriza; no ocultar faltantes.

## 6. S4 — Artículo, figuras y distribución

Título: *Sigma: Input-Bound Multi-State Hashing with Historical Feedback*. Manuscrito arranca S1, metodología se cierra S2, resultados S3, discusión y edición S4. No mezclar versiones ni resultados antiguos con evidencia nueva.

| Sección | Contenido | Insumo |
|---|---|---|
| 1 Introduction | problema y 4 contribuciones (arquitectura, discriminación, organización, coste) | M y H |
| 2 Related Work | iteración, estado ampliado, combinadores, XOF, compromisos, multicolisiones | bibliografía primaria contrastada |
| 3 Sigma Architecture | P,H,Z,t,k,layout,ventana y header | SIGMA.md |
| 4 Algorithmic Constructions | tres suites oficiales, pseudocódigo y recursos | núcleo |
| 5 Mathematical Properties | M1–M10, supuestos, juegos, límites | SECURITY-ANALYSIS.md |
| 6 Experimental Methodology | reducidos/anchura real, controles, muestras, seeds, estimadores, presupuestos | plan |
| 7 Structural Evaluation | T,W,D y H1–H9 | resultados |
| 8 Computational Evaluation | A,P, coste y rendimiento | resultados |
| 9 Discussion | alternativas de igual anchura/memoria/trabajo, negativos, alcance | síntesis |
| 10 Conclusion | hallazgos sustentados | ledger de evidencia |

Cuatro contribuciones: estructura, separación y ventanas, organización heterogénea, economía computacional. Revisar originalidad contra literatura antes de claim; las reducciones no constituyen una prueba de seguridad completa. No afirmar que ventanas son necesariamente superiores a XOF ni historia superior a memoria oculta genérica.

Figuras (nombres en plan.json, formatos CSV,JSON,SVG,PDF,PNG 300dpi):
| F | Paneles / fuentes |
|---|---|
| F1 Sigma Architecture | binding, causalidad, tres dinámicas (spec/C) |
| F2 Trajectory Separation | persistencia, estado oculto, coalescencia, binding (T/W) |
| F3 Window Discrimination | refinamiento por k, igual anchura, A vs A+W/A+XOF, búsqueda genérica (W) |
| F4 Structural Dependency | Hamming, rondas, matriz de intervención, fold, degradación (D) |
| F5 Computational Performance | latencia, throughput, memoria/spool, speedup (P1,5,6,7,8) |
| F6 Structural Cost and Adaptivity | descomposición, profundidad/ventana, historia/layout, selección (A,P2–4) |
| F7 Algorithm Tradeoffs | latencia/RSS, latencia/bytes evidencia, coste reducido/discriminación (P,W) |

Ejes y unidades explícitas, curvas teóricas discontinuas/identificadas, observaciones con marcadores/IC, colores por suite (Wide azul, Deep verde, DeepVector violeta), controles grises con marcadores distintos, legible sin color. F7 sólo Pareto entre propiedades comparables, no scoring ni eje bits de seguridad. CSV/JSON enlazan ledger, config, fuente, estimando, unidades, incertidumbre, cobertura y condición; no interpolar ausentes. Render desde mismo dataset, no ejecutar nuevas pruebas. T1 construcción/conformidad, T2 estructura/estadística, T3 computación; suplementario conserva celdas, negativos, detalles de análisis y datos de reproducibilidad.

Packaging: pyproject.toml, sigma/__init__.py, sigma/cli.py, README, SECURITY, LICENSE AGPL-3.0-or-later, MANIFEST.in, wheel/sdist, checksums y guía reproducción. Sólo sigma en wheel normal; referencias, experiments, spec/paper en research source/evidence package separado y reproducible. Mantener versión técnica del paquete y wire para compatibilidad; no usarla como nombre científico. CLI objetivo: sigmahash hash archivo --suite wide|deep|deep-vector, inspect evidencia, verify archivo evidencia (expected context/suite explícitos). Validación aislada sin Actions, no depender de checkout activo ni dependencias de análisis para importar sigma. Validar build/import/CLI/paridad, archivos incluidos y exclusión de campañas/datasets. Entrega publicable, no efectuar PyPI/release/merge sin aprobación.

Gate S4: todas las conclusiones trazables a pruebas/datos y límites, manuscrito terminado, figuras reproducibles, README/SECURITY y distribución probada, licencia y provenance preservadas. Revisión independiente de artículo, claims, paquete y correspondencia con especificación. No afirmar auditoría criptográfica externa.

## 7. Control de campañas y antiderroche

S1 -> S2 -> S3 -> S4; la teoría/artículo y estadísticas pueden prepararse en paralelo donde no haya dependencia, ninguna adquisición antes de S1/S2. Cada fase: leer especificación completa, implementar sólo obligaciones asignadas, ejecutar regresiones locales y pasar revisión manual por revisor distinto del implementador. Acta monótona de defectos (ID, evidencia, severidad, estado, reparación, revisión). Cierre requiere defectos relevantes corregidos o limitaciones explícitas aceptadas; no inventar revisores. Una auditoría detectada no crea nuevo carril. Revisión del cambio afectado y regresiones necesarias, no repetir ciencia válida por un cambio editorial. Guardar inventario de migración, hashes y pruebas; no reemplazar módulos válidos sin justificar.

Estados iniciales: S1 activo para consolidar, S2/S3/S4 pendientes. Se autoriza implementar este plan, no declarar gates superados sin evidencias. No abrir otros roadmaps. En caso de contradicción, conservar estado histórico, documentar resolución mínima y no cambiar silenciosamente factores, márgenes, cantidades o función matemática.

## 8. Reconciliación de cantidades y criterios

| Unidad | Cantidad |
|---|---:|
| C referencia/principal | 102 / 814 |
| C negativos/mutaciones | 48 / 12288 |
| T transiciones | 128160 |
| W trazas/transiciones/invocaciones transición máximas | 2457600 / 8847360 / 11796480 |
| W XOF/búsquedas de tabla | 163840 / 8320 |
| D1 evaluaciones | 7000 (4200 Sigma, 2800 estándar) |
| D3 transiciones | 400 |
| D4 vectores base/frame-escenarios/resultados | 163840 / 491520 / 1474560 |
| D4 llamadas máximas | 1146880 |
| A1/A2/A3 | 4800 preparaciones / hasta 240 continuaciones / 61920 layouts |
| P timings/instrumentación | 2460 / 240 |
| Contrastes/figuras/tablas | 9 / 7 / 3 |

No sumar clases de trabajo como muestras independientes. Todos los conteos de diseño fueron reconciliados con factores y cálculos; la potencia bajo supuestos se ha comprobado numéricamente, no es evidencia experimental. La viabilidad de W y del conjunto continúa pendiente de piloto real. Las cifras no son una orden de correr ciegamente.

## 9. Referencias de origen (sólo procedencia, no autoridad de campaña activa)

Fuentes preservadas en base ca21474ec911922d5297ab68aade67c67fde85cd: specification/sigma-v3.md, specification/sigma-v3-r12-5-history.md, specification/security-analysis-v3-r13.md, sigma/, reference/independent_v3.py, tests/vectors/test_v3_r125_vectors.py, docs/final-experiments/CURRENT-STATE.md, docs/final-experiments/final-analysis-methods.md, experiments/final_suite.py, experiments/final_analysis.py, experiments/r15_estimators.py, experiments/r15_data.py. Consultar por commit antes de retirar histórico de paper/sigma. Las ramas antiguas conservan todos los objetos Git.
