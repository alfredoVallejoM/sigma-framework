# C y D: contratos de implementación

Estado: implementación S2 y fixtures de desarrollo; no piloto ni adquisición confirmatoria ejecutados. Autoridad: `plan.json` y `../docs/SIGMA-PAPER-PLAN.md`. El runner conserva identidad, seeds, límites acumulados y receipts. Los ejecutores reciben seeds de bloque de 256 bits ya separados por `pilot`/`confirmatory`; no deciden tamaños de muestra ni generan seeds maestras.

## Contexto e inputs compartidos

`context_from_seed(seed,suite)` obtiene 32 bytes de `SeedStream(seed,"context")` y llama `paper_context(suite,context_seed)`: salt=context_seed, challenge vacío, application_context=`b"Sigma paper study"`. Las rutas de un vector y los algoritmos de un par comparten esos mismos bytes de contexto, salvo el ID/perfil propio de cada suite.

El mensaje usa `message_bytes(seed,size,corpus,counter)` del módulo común. El input0 de C es uniforme; el1 usa el patrón estructurado de 16 bytes pseudoaleatorios, contador u64be y relleno AA55. D1 usa sus corpus registrados. El flip de D1 es `SeedStream(seed,"flip").randbelow(8*size)`, numeración de bits MSB primero. D3 fija sus cuatro bits con `SeedStream(seed,"intervention",u64be(2))`, un `randbelow(512)` por componente, antes de observar efectos.

## C

- `reference_vector(seed,suite,size,input_index)`: uno de 102 vectores de referencia. El resultado contiene recipe, contexto, SHA256 del mensaje, digest y todos los intermediarios independientes. Los objetos de hasta 65.536 bytes se conservan exactos; los transcripts mayores tienen longitud/SHA256 y recipe completa. La referencia sólo importa stdlib.
- `check_route(vector,route)`: una evaluación de implementación contra el vector retenido. Rutas principales: bytes, file, reader-4096, reader-65536, incremental-4096 e incremental-1048576. La ruta bytes compara los intermediarios completos, incluidos frames, layouts, ramas e historias. InitFrame grande se hashea por streaming. Las demás comparan el digest exacto sin afirmar inspección de su traza.
- La fragmentación byte a byte usa incremental-1 en los 66 casos adicionales. thread-2/thread-4/process-2/process-4 corresponden sólo a las dos suites Deep y el primer contexto por tamaño: 136 casos. Total 612+66+136=814; la referencia se adquiere una vez por vector y se reutiliza por rutas.
- `negative_cases(seed,suite)`: 16 contratos por suite. Los primeros 12 requieren rechazo estructural; los últimos 4 son rechazo de contexto esperado, mensaje, estado alterado de igual anchura y ancla/header alterados por verificación completa. Un objeto sintácticamente aceptado no se declara autenticado.
- `mutation_block(seed,parser,mutation_class,mutations=256)`: 6 parsers × 8 clases × 256. Valor puede aceptar una mutación si ésta sigue siendo canónica; en ese caso se exige round trip exacto. Las clases estructurales tienen rechazo obligatorio. Se conservan índice, hash del input y resultado; la seed y transformación permiten regeneración. No se interpretan como evidencia criptográfica.

## D1 y D2

`d1_block(seed,size,corpus,pair_index)` devuelve una unidad de input independiente: dos mensajes de un bit de diferencia y cinco pares de algoritmos. Los 700 bloques del diseño son 3.500 pares/7.000 evaluaciones: 4.200 Sigma y 2.800 estándares. El endpoint de Sigma son los primeros 512 bits del primer estado público, sin header; los estándares usan sus 512 bits raw.

Cada Sigma conserva C,P,identidad SHA256 de fuente,t,k,todos los estados y compromisos históricos, y las cuatro ramas por transición cuando corresponden. Cada fila lleva índice absoluto. D2 consume exclusivamente esos bytes: Hamming nativo de estados, digest de historia de 64 bytes y ramas, cobertura y diferencias t/k. La comparación de ventanas por posición lleva ambos índices y se mantiene separada de las comparaciones de mismo índice. No se ejecutan nuevas trayectorias para D2.

## D3

`d3_block(primary_pair)` admite únicamente los primeros 40 inputs izquierdos de la celda D1 primaria 128 B/uniforme. Conserva exactamente C,P,H_2 y S_2 del DeepVector. Genera base y cuatro intervenciones (un bit por componente), compartidas entre ambos tratamientos: 10 transiciones por bloque, 400 en diseño.

VectorCoupled reutiliza `_history_deep_transition` canónico. ComponentOnly llama a la misma primitiva por rama y consume exclusivamente su propio componente de 64 bytes y metadata fija. Su input raw es el frame length-delimited común:

```text
E("sigma-paper/D3/component-only/v1";
  C, P, H_2, u64be(2), u16be(branch_index), u16be(algorithm_id), own_component)
```

No se incluye el vector completo ni se cambia P/H al intervenir; no es una suite oficial ni un digest canónico. Se retienen los outputs base/intervenidos y matriz4×4 de changed bits. El sumatorio fuera de diagonal permite recalcular H6 sin redondear ratios.

## D4

`d4_block(seed,frames=4096)` genera un contexto de 32 bytes con `SeedStream(seed,"context")`. Para cada índice y rama j=0..3, se evalúa la correspondiente primitiva registrada sobre:

```text
E("sigma-paper/D4/branch/v1"; C, u64be(frame_index), u16be(j))
```

Los primeros 4 bits MSB dan un entero 0..15. Los tres escenarios comparten esos cuatro valores base: Healthy, ConstantBranch (primero0), CorrelatedBranches (replicar primero). Un único SHA512 por escenario consume:

```text
E("sigma-paper/D4/fold/v1"; C, u16be(16), bytes([v0,v1,v2,v3]))
```

C es fijo por bloque. El frame de fold no contiene índice de candidato ni etiqueta de escenario; vectores iguales siempre tienen input de fold idéntico. WideFold usa prefijo 16 bits, ScalarFold su prefijo 4 bits, VectorOutput concatena los cuatro nibbles en orden. Los counts de clases y pares se calculan con enteros; `C(WideFold)-C(VectorOutput)>=0` es una comprobación de la función determinista. El fold constante negativo se deriva sin nueva adquisición.

Se retiene un array base u1 de shape(N,4), y tres arrays de fold big-endian `>u2`, shape(N,). Son 10 bytes por frame; no se triplica el mismo vector ni se guarda un archivo por candidato. Cada array tiene hash, shape, dtype y bytes. `d4_values` valida esas identidades y reconstruye las tres representaciones. Las llamadas primitivas y bytes de input se incrementan al ejecutar cada hash: 4 ramas + 3 folds por frame, no estimación por un factor observado después.

## Procedencia y validación

`distance` conserva la operación XOR/bit_count de `_distance` en `experiments/final_suite.py` de la base ca21474; añade rechazo de anchura cero. Se reaprovechan fuente/trajectoria/frame/codecs del núcleo canónico y referencia independiente. No se importa ningún runner ni dataset histórico. Las nuevas recetas D3/D4 están fijadas arriba antes de adquirir.

`tests/unit/test_paper_conformity.py` y `test_paper_dependency.py` usan sólo inputs/arrays pequeños de desarrollo. Cubren rutas, negativos, todas las clases de mutación, recomputación de distancias, índices/cobertura, causalidad ComponentOnly, clases de fold y corrupción de arrays. No acreditan la cobertura de adquisición C/D completa ni resultados científicos.
