# Dictamen integral independiente RUST-6.4

**Decisión: ACEPTO LA ENTREGA REVISABLE en el alcance permitido de Linux x86_64 GNU**, con native10/wheel11 y la corrección del binding Go `57e6a339880e39532ef80da104f32566ac1cbcbe`. La decisión conserva pendientes la integración histórica completa de 5.2 y los otros hosts. No es aceptación literal de todo el plan ni autorización de cambio de motor predeterminado, main, merge, release o Actions.

Revisor identificado y atestante: **`/root/rust_integral_closure_review`**, agente Codex, 2026-12-25. No participé en la implementación nativa ni en el productor/análisis de coste. Identifico mis comprobaciones nuevas y la evidencia independiente previa de la que depende el dictamen; una huella SHA256 autentica bytes, no demuestra por sí sola autoría ni corrección.

## Cinco dictámenes separados

| Área | Dictamen | Alcance y evidencia decisiva |
|---|---|---|
| Funcionalidad | ACEPTADA EN ALCANCE LINUX GNU | Contratos sellados, cierres actuales0–3, oráculos originales y matriz actual native10. Los seis comandos Rust exigidos pasaron, con184 tests debug y184 release;12 684 casos,814 rutas y CLI105casos/335comandos. No se arrastran ejecuciones de candidatos fallidos a native10. |
| ABI | ACEPTADA EN ALCANCE DOCUMENTADO | Los43 símbolos públicos reales coinciden con el header construido; libc/glibc y artefactos exactos identificados. Revisados préstamos, salidas inicializadas, copia corta/repetida, procedencia de resultados, callbacks, estados, cancelación y liberación. La memoria arbitraria inválida y la destrucción infringiendo el contrato del llamador no están cubiertas. |
| Bindings | ACEPTADOS EN ALCANCE FUNCIONAL DECLARADO | Wheel11 real en CPython3.10.22/3.13.18,43 módulos exactos, B–F,394 funciones originales y50 métodos adaptador por intérprete (agregadoJUnit107=50nodos+57subtests). Go corregido: tres regresiones -race reproducidas por mí y matriz C++/Go decodificada de nuevo. El literal completo de5.2 sigue PENDIENTE. |
| Plataformas | LINUX X86_64 GNU ACREDITADO | Este host y artefactos GNU/glibc2.39. Linux aarch64, macOS arm64 y Windows x86_64 siguen PENDIENTES y no se anuncian. No se infiere manylinux ni compatibilidad por mera construcción condicional. |
| Coste software | MEDICIÓN FINAL ACEPTADA; DECISIÓN `REVIEW_MATERIAL_REGRESSION` |296piloto,4120confirmación,960observaciones;74celdas/1030bloques emparejados. Cuatro primarias con regresión material y dos inciertas. Sin mejora general, sin explicación causal del coste y sin autorización de cambiar el motor predeterminado. |

## Identidad, cambio integral y método

Plan: `a9ea0bf16e8a772f2d5bd6277cb69ba8f082e5a9`; Python original: `db8d3848a1e0c43d69837d2d9385464c481193df`; fuentes nativas compiladas: `ee60220b400e177aed5380f9ed68a40d7ac712a5`; checkout limpio de adquisición y primera revisión: `b326a052fe4cbb2ee1869eb0931b8a579db6676d`. La corrección posterior Go se identifica por su commit propio; los datos A/B/C/D no se relabelan como medición de ese binding.

El diff real contra el plan contiene1257 rutas antes de la corrección Go, incluidas fuentes, fixtures, recibos y licencias; su tamaño no equivale a líneas de lógica nuevas. Revisé el código conectado por contratos y riesgos: codecs acotados, inicialización/transición/retención, fuentes y snapshots, spool e incremental, validación de backends externos, workers, observadores, frontera C, ownership Python, wrappers Go/C++ y clientes de coste. Contrasté los cierres previos y sus límites. No afirmo una segunda lectura individual de todos los618 sitios unsafe: el inventario previo identifica442 de producción y176 de tests,591 con identidad exacta y27 cambiados individualmente releídos por el revisor previo. Mi lectura manual cubrió los límites críticos y el adaptador mmap; el núcleo conserva `forbid(unsafe_code)`.

Mi verificador congelado contrastó111 entradas nativas contra GitEE602, GitB326, checkout y archivo de fuentes,43 módulos wheel11 contra Git y checkout,38 módulos Python originales intactos, cuatro payloads nativos,43 exports y560 referencias a archivos mediante tamaño/SHA. Los siete contratos conservan sus bytes del plan. La concordancia posterior vuelve a comprobar111 entradas,43 módulos y los136 artefactos expandidos del manifiesto de coste, además de las diez fuentes Go finales. El recibo final enumera las identidades verificadas.

Wheel11: `39a664723ff1e660391e9480a1c855d71326e4e754f73a00444fb2aadc1eb854`; libsigma.so: `9f4eead3d9a0a25e061f9cee616c818cc2a6caaa38475c8b68f9bbca76f3ba8b`.

## Defectos, regresiones y cierre Go

La primera revisión del ledger congelado verificó114eventos/tip `3bce57f6dbe7844e2c66368955b4fc8c8203b78addaa6ae1bf991d4610c7a8e3` y cero defectos obligatorios registrados abiertos. Esa constatación no sustituyó buscar defectos nuevos: encontré `go-concurrent-close-and-context-cancellation` en5.3 y lo registré en `finding-go-5.3.json` antes de aceptarlo.

El wrapper Go anterior dejaba Close concurrente al llamador, sin coordinación de `handle.p`, y carecía de evidencia de traducción desde `context.Context`. El fix57e6a339 mantiene préstamos durante31 consumidores, incluso ambas etapas de copia; Close impide préstamos normales nuevos, espera a los usuarios y libera una sola vez; sus aliases esperan la misma finalización. Request sigue disponible para cancelar usuarios existentes mientras el token espera Close. No se mantiene el mutex sobre C. La documentación conserva la exclusividad mutable del ABI y prohíbe esperar el propio Close desde un callback activo. El ejemplo y la prueba con lector C bloqueado por canales detienen/unen el watcher antes de liberar su token; no se añadió API pública innecesaria.

Reproduje de forma independiente, sobre las fuentes finales del worktree, exactamente tres regresiones con:

```text
go test -race -p 1 -count 1 -timeout 0 -v -run '^Test(CloseWaitsForLeaseAndAllAliases|ConsumerContextCancellationDuringClose|AcquisitionErrorsReleaseEarlierOwners)$' .
```

Las tres pasaron, stderr vacío. La única compilación nueva de mi revisión fue ésta, autorizada después de encontrar la brecha: guard agregado1999998976bytes efectivos/swap0/jobs1, sin timeout CPU/reloj, pico del servicio136675328bytes, ceroOOM. Mis escrituras de cache/temporales quedaron en esta carpeta. No recompilé Rust ni repetí matrices de coste. Un intento previo no alcanzó el guard por acceso al bus denegado en sandbox; se conserva el diagnóstico y la misma orden autorizada pasó con escalación.

Un segundo script propio, sin importar helpers del productor, decodificó los raw de384casos y45184campos de cada cliente C++/Go:768casos/90368campos,96negativos originales y236comandos suplementarios exactos. Los126contratos por cliente (40/43/43) coinciden. Verificó las diez fuentes Go contra el commitfix y la copia ensayada. El defecto quedó VERIFIED con recibo identificado; el ledger117 preserva OPEN→FIXED→VERIFIED y termina en `fdf35dd84e215920c0a70c09d62d1b8e00a4187bf78c412322c608884e445449`, sin defectos obligatorios abiertos. Los eventos posteriores de aceptación deben conservar este prefijo y su alcance.

El defecto anterior de confianza del backend público sigue corregido: incluso BuiltinSchedulerBackend externo se recalcula. La vista compatible se suprime sólo para esa recomputación adicional y las llamadas físicas reales se cuentan. Leí esa distinción y su regresión independiente; no acepté una bandera o nombre externo de confianza.

## RUST-6.1 a6.4

| Ticket | Dictamen en el alcance permitido |
|---|---|
|6.1| ACEPTADO: congelación, piloto y calibración antes de confirmación, matrices e identidades concordantes. |
|6.2| ACEPTADO COMO DIAGNÓSTICO LIMITADO DECLARADO: perfil nativo wall separado añadido después de confirmación, sin optimización ni selección de otro candidato. CPU/instrucciones y perfil .so permanecen UNAVAILABLE. No se falsea la cronología. |
|6.3| ACEPTADO COMO MEDICIÓN: raw final completo y estadística verificada; decisión negativa sobre las cuatro regresiones materiales conservada. |
|6.4| ACEPTADO PARA ENTREGA REVISABLE LINUX PERMITIDA: cinco dictámenes separados, defectoGo verificado, rollback del artefacto final y cero obligatorios abiertos. El plan literal global permanece incompleto por5.2/otros hosts. |

La revisión de `/root/rust_cost_review` autenticó12378identidades,306referencias originales,240comparaciones compatibles y465artefactos suplementarios, incluidos77antes aplazados. Revisé su productor, script independiente y recibo. La reproducción del analizador fue byteidéntica; su segundo verificador, sin imports del analizador, comprobó74celdas y seis bootstraps de50000réplicas/semillas fijadas, Bonferroni y cuantiles lineales a tolerancia1e-12. No repetí esa auditoría completa sólo por repetirla.

Análisis SHA: `4c322c4cf1316ba0a6c12adf93788c40a13378daf9279ab9bf0a8f4f4d92793c`, COMPLETE, sin failures/pending. A/D geométrico Wide1/64MiB, Deep1/64MiB, DeepVector1/64MiB: **0.782970,0.651653,0.992884,0.653346,0.976038,0.683422**. Los intervalos son aproximados y las celdas de cinco repeticiones son descriptivas. RSS es pico de vida del proceso con warmups; el RSS hijo no es suma; muestreo no prueba picos exactos ni ausencia continua de carga ajena. Métricas no medidas permanecen null. No se exige ganancia para declarar funcional el port.

## Perfil nativo, rollback y archivos

Comprobé el wrapper de fases y derivé sus llamadas desde los sitios estáticos, conservando432/588/618eventos balanceados y wires completos coincidentes. Exclusivos suman cobertura raíz; inclusivos se solapan; ausentes son null. Dos selfchecks pasaron y el control inválido conserva exit2/FAIL. Es wall del hilo coordinador sobre todoBmain, doswarmups+lote1, con overhead sin corregir. No es CPU/instrucciones ni .so instalada, y no se extrapola128B a1/64MiB. El primer fallo del comparador externo se conserva: corrigió un supuesto Layout y reutilizó0321sin repetirlo;0323/0324se ejecutaron una vez.

Leí ambos stderr perf: el original falla por helpers del wrapper con PATH vacío, antes de alcanzar capacidad kernel; el nuevo ELF separado alcanza el kernel y rechaza cycles:u con perf_event_paranoid4/capacidades, exit255. No se ejecutó perfil D ni se cambió política global.

Revisé el rollback real wheel11 y lo contrasté de nuevo sin instalar ni ejecutar paquetes:26comandos/52streams exactos,38módulos físicos por intérprete restaurados contraGitBASE, sin_lib, y18archivos preservados:6digestwires,6contextos,6mensajes. Los readbacks registrados después de restaurar incluyen mensaje/contexto correctos e incorrectos. No se atribuye el rollback de un wheel anterior al final.

Verifiqué sin extraer todos los miembros del bundle de coste:12057payloads/81951289bytes más el manifiesto embebido2287070bytes,12058miembros regulares únicos/rutas seguras y84238359bytes totales. SHAarchivo `79ba245808d9ba5740b7525ec90d991609ce97f6b2ef851ab7f5d96570594d67`; SHAmanifiesto `8c1a2caa1fc5b4e92021c1b894c840ff596a6eb7b4454084b3d1ba72d1fc5496`. Los27externos están identificados. Fuentes/diagnósticos v1 de dos supuestos erróneos de mis verificadores (rutaheader y suma del índice) quedan preservados; corregirlos no cambió producto ni raw.

## Límites conservados

La aceptación5.2 cubre55importsSigma observados en diez archivos y dos tests funcionales, no importación/integración de módulos históricos completos ni entrypoints científicos. No importé ni ejecuté esos estudios ni investigación de dureza criptográfica.

No se ejecutaron Miri1.99no disponible, Valgrind ausente ni sanitizers internos Rust. Los seis clientes C/C++ de ownership incluyen dos clientes dinámicos instrumentados con ASan/UBSan; la prueba Go -race cubre el adaptador, no el motor Rust. No se certificarán punteros arbitrarios, todos los intercalados, hosts no medidos, manylinux, rendimiento Go/C++ o ventajas causales del intérprete.

No se repitieron campañas completas, instalaciones ni compilaciones Rust porque fuentes/payloads/datos relevantes conservaron su identidad. El riesgo de regresión de coste permanece visible y exige otra decisión antes de cambiar el motor predeterminado.
