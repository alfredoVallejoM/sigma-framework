# RUST-0.2 y RUST-0.3 · Contratos del arnés diferencial

La referencia funcional procede de `db8d3848a1e0c43d69837d2d9385464c481193df`;
las recetas y comprobaciones de planificación, de
`a9ea0bf16e8a772f2d5bd6277cb69ba8f082e5a9`. El generador comprueba los blobs
Git y conserva SHA-256 de las fuentes antes de importarlas. Nunca importa un
motor Rust ni usa sus respuestas para construir expectativas. No ejecuta el
runner científico ni pruebas de dureza, búsqueda de ataques o estadística.

## Entradas, expectativas y procedencia

`conformance/fixtures/cases.jsonl` enumera identificadores, clases, procedencia,
ruta operativa, contexto completo e input de cada comparación. `manifest.json`
liga el catálogo y los archivos auxiliares mediante longitud y SHA-256. Los
archivos `expected/*.json.gz` contienen JSON íntegro comprimido, con todos los
bytes como `{"hex":"..."}`. La compresión no sustituye valores por hashes.

| Clase | Casos diferenciales | Origen de la expectativa |
|---|---:|---|
| KAT original | 3 | Corpus histórico íntegro, cotejado además con la referencia independiente |
| Baseline funcional | 814 rutas de 102 entradas | `reference/sigma_reference.py::evaluate_suite`, con las 25 comprobaciones intermedias originales en la ruta bytes |
| Formas de ventana | 279 | Índices sellados en `docs/rust/evidence/windows.csv`, sin seleccionar entradas desde el candidato |
| I/O grande | 12 rutas de 6 entradas | Objetos completos retornados por el script original de I/O y comparación exacta de cada par de rutas |

Total del catálogo generado: **1108** resultados. Son casos de ingeniería que se solapan;
no se interpretan como observaciones científicas independientes.

La ruta bytes de baseline, los KAT y las ventanas incluyen binding, componentes
del ancla y firma conjunta, parámetros, layouts, colocaciones, historias,
bindings de ronda, INIT, frames, ramas, folds, estados, cabecera, ventana y
digest completos. Las demás rutas baseline exigen contexto y digest completos,
igual que su comprobación original. I/O grande conserva contexto, parámetros,
cabecera, ventana y digest completos; no acredita aún sus intermedios por
streaming. Ese requisito permanece abierto en RUST-2.5.

Los mensajes baseline de hasta 4097 bytes y todos los mensajes pequeños están
en hex. Los mayores se conservan completos en `inputs/*.bin.gz`, junto a receta,
longitud y huella. Los archivos grandes se describen mediante una receta exacta:
concatenar 64 o 256 páginas; la página de índice `i`, desde cero, es
`SHAKE256(b"sigma-port-io/" + bytes([i])).digest(1048576)`. La longitud y huella
del mensaje completo están en el caso. Así se puede regenerar el input sin
retener 256 MiB en Git ni depender del candidato.

Se reproducen también los 48 negativos de `baseline.py`. Sus resultados
individuales no son todavía fixtures diferenciales de rechazos; su incorporación
con inputs íntegros corresponde a RUST-2.4. No confundir la reproducción de la
base con la aceptación del futuro motor.

## Protocolo de resultados JSONL

Cada línea contiene exactamente estas cinco claves:

```json
{"schema":"sigma-conformance-result-v1","case_id":"baseline/0321/0/0/file","engine":{"implementation":"sigma-core-rust","artifact_sha256":"<64 hex minúsculas>","source_commit":"<40 hex minúsculas>"},"status":"ok","outputs":{"context":{"hex":"<bytes completos>"},"digest":{"hex":"<bytes completos>"}}}
```

`outputs` coincide en claves, tipos y valores con el JSON de `expected_file`.
Una lista conserva su orden. Un booleano no equivale a un entero. El conjunto
de resultados puede llegar en otro orden, pero debe contener cada `case_id`
exactamente una vez y todos deben tener la identidad esperada del motor.

El ejecutor fiable aporta `--engine engine.json`: implementación, SHA-256 del
artefacto que acaba de ejecutar y commit. El comparador exige igualdad exacta
en cada respuesta; no demuestra por sí solo que un proceso no mienta sobre su
identidad. El recibo de ejecución debe ligar el comando y los bytes del binario
real. No se acepta un fallback Python como motor nativo.

El driver comprueba la integridad del catálogo y de las expectativas consultadas,
rechaza IDs inesperados, repetidos u omitidos, errores, estructuras mal formadas,
motor distinto y cualquier divergencia de salida. Limita líneas y expectativas
descomprimidas a 16 Mi caracteres. Conserva sólo el primer desacuerdo, con
`case_id`, motivo y ruta del campo cuando procede. No copia mensajes completos
al diagnóstico. Una ruta de expectativa no puede escapar del directorio de
fixtures.

La revisión independiente detectó dos límites inicialmente incompletos: lectura
íntegra antes de validar tamaño y JSON muy anidado sin diagnóstico conservado.
Ahora se compara `stat` con el tamaño esperado antes de leer, se calcula SHA-256
en bloques de 65536 bytes, se detecta crecimiento durante la lectura y se limita
la lectura del manifiesto. `RecursionError` se convierte en `invalid-input` y
conserva el primer diagnóstico. Las regresiones usan archivos dispersos de
64 MiB, un manifiesto que supera el límite y JSON con 10000 niveles; pasan dentro
de las 16 pruebas del driver. El [recibo](conformance-receipt.json) mantiene
separadas corrección local y verificación independiente.

## Ejecución y límites de aceptación

Desde la raíz del worktree, emplear siempre el launcher limitado preparado por
el coordinador para ejecutar generadores o clientes que puedan compilar:

```sh
/home/alfred/Documentos/python/sigma-framework/.sigma-runtime/rust/run-limited \
  python3 -B -m conformance.generate --output /tmp/sigma-fixtures-reproduction-new
python3 -B -m unittest conformance.tests.test_driver -v
python3 -B -m conformance.driver \
  --fixtures conformance/fixtures/cases.jsonl --results /tmp/run/results.jsonl \
  --engine /tmp/run/engine.json --diagnostic /tmp/run/first-failure.json
```

El generador exige un directorio de salida inexistente. Para reproducir, elegir
otro directorio y comparar contenido y manifiestos; no reemplazar expectativas
por el candidato. El primer diagnóstico se crea exclusivamente y una ejecución
posterior con esa ruta se rechaza, conservando el archivo anterior.

Las plataformas y umbrales de coste se fijan en [DECISIONS.md](DECISIONS.md).
La generación terminó con los 1108 casos y las 511 entradas de archivos
verificadas. El [recibo de integridad](conformance-integrity.json) registra sus
huellas y cobertura; el JSON íntegro de expectativas suma 192 438 065 bytes,
con máximo por archivo de 2 986 725 bytes, dentro del límite del lector.
Las pruebas del driver ejercitan deliberadamente respuestas erróneas, omitidas,
repetidas, de otro motor y otros fallos de integridad. Son pruebas del arnés;
no acreditan ninguna implementación nativa. La aceptación independiente de fase,
los clientes nativos, sus plataformas, las rutas adicionales de digest sin traza,
codecs y pruebas completas de recursos siguen sujetos al plan.
