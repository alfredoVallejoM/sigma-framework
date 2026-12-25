# Qué está costando tiempo en Sigma

Revisión de la base `dc18e0e4fd17d2f84bf086203644e0a1fe714732`. Se conserva el [expediente de entrega](../rust-implementation/native10-final-linux-review.md), incluido su alcance limitado. **La pérdida de rendimiento es reproducible en los datos. Falta aislar causalmente algunos componentes nativos.** Los porcentajes de este documento expresan tiempo adicional. Los cocientes de [baseline.csv](baseline.csv) usan tiempo del numerador dividido por tiempo del denominador.

## 1. Por qué el plan dejó pasar esto

La [fase 6](../rust/MIGRATION-PLAN.md) empezó a medir formalmente tras las integraciones. La [regla anterior](../rust/PERFORMANCE.md) distinguía entrega funcional de sustitución del motor y bloqueó correctamente el cambio predeterminado. Permitía cerrar la entrega de ingeniería tras registrar el coste adverso y revisarlo. Faltaban cuatro requisitos para cumplir el objetivo de aceleración.

| Omisión | Consecuencia comprobada | Cambio en esta campaña |
|---|---|---|
| Sin presupuesto comparativo desde el primer recorrido vertical | Los diseños de propiedad, proveedores y proyección se propagaron antes del ensayo integral | Medición separada por causa antes de integrar, junto con el contrato funcional |
| La tarea 6.2 dependía del piloto pero carecía de un mínimo de tamaños y de una obligación de explicar cada pérdida | En [STATUS](../rust-implementation/STATUS.json) constan `candidate_optimization_performed=false` y `profiling_after_primary_acquisition=true`. El perfil nativo posterior cubrió tres entradas de 128 B | Reabrir el objetivo de coste con perfiles grandes previos a la confirmación y un ensayo controlado por causa |
| Sólo seis celdas de tiempo tenían decisión primaria | La degradación de estructura, lectores, incrementales y archivos podía permanecer descriptiva | Las 74 celdas tienen poder de bloqueo. Se conserva el análisis primario |
| Bastaba con informar contadores ausentes y con aprobar la revisión del coste | Faltaron datos de copias, lecturas internas y proveedor para separar causas | Cada cambio tiene una medición requerida. Una medición ausente deja el diagnóstico pendiente |

La planificación fue insuficiente para el objetivo de rendimiento. Un informe válido de una regresión verifica la medición. La corrección de esa regresión tiene otra condición de salida. Se preserva el registro anterior y se abre una campaña nueva.

## 2. Qué se ha comprobado

A es la distribución original de Python. B es la API Rust. C es el cliente de ABI C. D es la distribución nativa utilizada desde Python. El expediente se obtuvo con CPython 3.13 en un Intel Core i5-6600 sobre Linux GNU. Las fuentes compiladas se identifican en el informe original. Los cambios posteriores de Go y documentación no cambiaron el motor medido.

El [reproductor](../../tools/sigma_perf_replay.py) comprueba la huella del archivo, los clientes y el orden, la entrada y el contexto comunes, el tiempo por operación, los resultados y las 960 observaciones instrumentadas aparte. Reconstruye 4.120 respuestas ordinarias en 1.030 bloques, 296 medianas, 370 razones y seis intervalos a partir de las filas originales. Coinciden con el análisis archivado dentro de la tolerancia de 1e-12 para razones e intervalos. Los cuatro clientes reportan los mismos recuentos lógicos en los 240 bloques instrumentados. Esto deja fuera las copias, las lecturas físicas y parte de la comprobación de coherencia.

| Familia | Celdas | D tarda más que A | B tarda más que A | Qué aislar |
|---|---:|---:|---:|---|
| P1 bytes | 12 | 6 | 4 | Coste fijo y por MiB |
| P5 lector | 9 | 6 | 6 | Núcleo y captura |
| P6 incremental | 12 | 6 | 6 | Coste por actualización |
| P7 estructura y verificación | 12 | 9 | 1 | Proyección y verificación completa |
| P8 ejecución paralela y serial de referencia | 20 | 2 | 0 | Conservar ganancias sin cambiar backend |
| Archivo con copia privada | 9 | 7 | 6 | Diferencia entre B/C y D |
| Total | 74 | 36 | 23 | Ninguna media global decide la entrega |

Los recuentos comparan medias geométricas puntuales por celda. Entre las seis primarias, cuatro tienen regresión material y dos son inciertas. Las otras 68 son descriptivas, 30 de ellas con sólo cinco bloques. No se declaran 36 regresiones estadísticamente probadas. Los casos con archivos, lectores e incrementales son cargas de ingeniería. Aún falta verificar la mezcla de los consumidores reales.

## 3. El cambio de régimen

| P1 en serie | A ms | B ms | C ms | D ms | A/D e intervalo simultáneo aproximado |
|---|---:|---:|---:|---:|---|
| Wide 1 MiB | 41,62 | 46,44 | 46,01 | 52,57 | 0,783 [0,727, 0,845] |
| Deep 1 MiB | 52,87 | 46,69 | 46,75 | 53,89 | 0,993 [0,872, 1,131] |
| DeepVector 1 MiB | 68,26 | 58,70 | 58,73 | 65,59 | 0,976 [0,874, 1,080] |
| Wide 64 MiB | 1936,40 | 2922,67 | 2882,80 | 2978,10 | 0,652 [0,649, 0,654] |
| Deep 64 MiB | 1945,96 | 2916,27 | 2870,43 | 2971,72 | 0,653 [0,650, 0,656] |
| DeepVector 64 MiB | 2539,19 | 3669,08 | 3624,49 | 3714,93 | 0,683 [0,680, 0,687] |

Tiempos de las columnas por mediana. Los cocientes usan bloques emparejados. En 64 MiB la penalización de B frente a A es del 44,3–50,9 %, la de D frente a B del 1,4–1,9 %. La mediana CPU/tiempo real de B está entre 0,9999 y 1,0000. La pérdida también aparece con el lector de 256 MiB, donde D/B queda entre 1,000 y 1,003. Son indicios de trabajo de CPU común a las rutas nativas. La espera de disco o sólo la frontera Python explican mal ese patrón. La razón CPU/tiempo real no separa instrucciones, latencia de memoria y copias.

### Comprobación adicional de A en esta revisión

Se han contrastado los 38 módulos originales con sus huellas, regenerado entradas de la repetición 00 con sus identidades y comparado los bytes completos al calentar y al perfilar. [Perfiles de bytes](reference-profile.json) y [de archivos](reference-files.json) obtenidos con [este programa](../../tools/sigma_perf_reference.py), CPython 3.12.16 y AMD EPYC 9V74. Un calentamiento y una observación perfilada por caso. Se repitió el lote de bytes al añadir atribución de llamadas para archivos. El primer recorrido dio 92,25–95,57 % a 64 MiB. Se publica la ejecución completa del programa final, sin seleccionar tiempos mínimos.

| Fracción de tiempo propio de los métodos nativos `update` en cProfile | Wide | Deep | DeepVector |
|---|---:|---:|---:|
| 128 B | 1,10 % | 0,93 % | 1,06 % |
| 8 KiB | 1,12 % | 1,32 % | 2,17 % |
| 1 MiB | 50,05 % | 17,06 % | 23,63 % |
| 64 MiB | 95,25 % | 92,88 % | 92,47 % |
| Archivo 256 MiB | 94,63 % | 88,57 % | 96,16 % |

En esos 15 casos se obtuvo exactamente la salida esperada. Los métodos observados corresponden a `_hashlib.HASH` y `_blake2.blake2b`. El perfil introduce coste de observación y el equipo es distinto. Estos porcentajes identifican dónde trabaja A, sin medir la velocidad relativa de B. Como ejemplo, si el 95 % permaneciera idéntico y el 5 % restante desapareciera, el máximo bajo esa hipótesis sería 1/0,95 ≈ 1,053×. Un port que encarece el trabajo mayoritario puede perder toda la ganancia en coordinación.

### Hipótesis principal y prueba que puede descartarla

El [original](../../sigma/crypto/primitives.py) delega en hashlib. El [núcleo nativo](../../crates/sigma-core/src/crypto/primitives.rs) emplea las dependencias de [Cargo.toml](../../crates/sigma-core/Cargo.toml). La implementación y las opciones de compilación forman parte de la comparación. Los registros de 64 MiB muestran 9 actualizaciones lógicas de escala del mensaje en Wide y Deep y 12 en DeepVector, contando dominios y algoritmos con al menos el tamaño de la entrada. Son contribuciones de tamaño completo a los acumuladores, no nueve o doce lecturas de disco. Hay comprobaciones adicionales de identidad de fuente en [preparación](../../crates/sigma-core/src/binding/prepare.rs) y [encuadre](../../crates/sigma-core/src/rounds/framing.rs), también presentes en Python.

B y C pierden casi lo mismo. La primera intervención debe mantener constantes API, bytes, troceado, comprobaciones, compilación y salida y comparar el coste por fase con un proveedor equivalente. Si igualar el proveedor no reduce de forma reproducible la brecha, se descarta como explicación suficiente. Separar entonces movimientos de memoria, pasadas, materialización de registros y tiempos de coordinación. Los datos actuales no permiten adjudicar un porcentaje exacto a cada proveedor.

## 4. Cuatro diferencias localizadas en el código

### 4.1 Propiedad de la entrada

B entra en [api::hash_bytes](../../crates/sigma-core/src/api.rs) y [evaluate_bytes](../../crates/sigma-core/src/rounds/evaluate.rs) crea `message.to_vec()`. Los trozos de [BytesSource](../../crates/sigma-core/src/sources/mod.rs) se prestan después. C usa [BorrowedBytes](../../crates/sigma-ffi/src/operations.rs) durante la llamada. En D, [BytesSource](../../bindings/python/sigma/sources/canonical.py) conserva el objeto, [byte_input](../../bindings/python/sigma/_native.py) copia al búfer ctypes y [source_bytes](../../crates/sigma-ffi/src/python_bridge/source_state.rs) crea almacenamiento propio.

A 64 MiB, las medianas de RSS máxima del proceso son aproximadamente B 130,5 MiB, C 66,7 MiB y D 217,3 MiB. B y C difieren en unos 64 MiB y muy poco en tiempo. El ahorro de memoria tiene una prueba concreta. Eliminar la copia por sí sola difícilmente recuperará el segundo perdido. RSS incluye preparación y calentamiento. No equivale a bytes asignados por operación.

### 4.2 El coste de volver a construir la respuesta

En P7 estructura, B tarda 8,6–10,1 µs, C 13,3–14,9 µs, A 176,8–180,4 µs y D 3.102–3.206 µs. A/D invertido implica 17,2–17,9 veces el tiempo de A. La lectura del mensaje está fuera del cronómetro. Los dos tamaños identifican el origen de la evidencia. La operación sólo recibe la evidencia.

El [cliente](../../benchmarks/native/python_client.py) pide `verify_structure`. [Digest.from_bytes](../../bindings/python/sigma/outputs/digest.py) lleva a [decode y project](../../bindings/python/sigma/_values.py). El [proyector nativo](../../crates/sigma-ffi/src/python_bridge/values.rs) serializa hijos que se vuelven a decodificar. En el recorrido normal de un Digest válido se deducen del código diez decodificaciones, contando dos descriptores y dos objetos de parámetros, más dos lecturas de secuencias de algoritmos. Cada [private_call](../../bindings/python/sigma/_native.py) consulta metadatos, recupera cada escalar y pide longitud y contenido por cada bloque no vacío. Sólo el contexto lleva 18 escalares. Una llamada de API origina decenas de cruces. Confirmar el recuento en D instalado antes de cambiarlo.

Otro recorrido afecta al hash ordinario. Aun con `retain_trace=False`, [la proyección de la evaluación](../../bindings/python/sigma/rounds/trajectory.py) materializa contexto, parámetros, preparación, cabecera y ventana. El Digest final consume contexto, cabecera y ventana. Ya existe `_digest_from_native_result`. El perfil histórico de D de 128 B registra 208 llamadas a `_native.call`, 56 a `copy_bytes` y 1.504 a `_drain_frees`. Son observaciones de hash, no recuentos de P7. Hay que medir la proyección completa y el consumo de sus campos, preservando los objetos que devuelve la API pública.

### 4.3 Archivos con copia privada

A 256 MiB, D tarda entre 21,0 % y 25,2 % más que B en archivo, frente a menos de 0,3 % en lector. [Rust](../../crates/sigma-core/src/sources/io.rs) usa [spool privado](../../crates/sigma-core/src/sources/spool.rs). [D](../../bindings/python/sigma/sources/io.py) crea una copia con nombre y la reabre como [StableFileSource](../../crates/sigma-core/src/sources/file.rs). A sigue una [ruta análoga](../../sigma/sources/io.py). Esta fuente calcula una identidad adicional en cada lectura completa. En A se observaron 1.280 llamadas a update desde iter_chunks por archivo de 256 MiB. Con trozos de 1 MiB concuerda con dos pasadas de captura y tres de evaluación. En D la atribución temporal exacta sigue pendiente. Comparar ambos recorridos bajo las mismas garantías de estabilidad y detección de cambios.

### 4.4 Actualizaciones pequeñas, verificación y paralelismo

Con 16 MiB y entradas incrementales de 4 KiB, D tarda 15,7–20,4 % más que B. Con entradas de 1 MiB queda en 3,0–3,5 %. [Hasher.update](../../bindings/python/sigma/sources/incremental.py) prepara el búfer y cruza la frontera 4.096 o 16 veces. El cliente Python también crea porciones. Medir ambas contribuciones. Cualquier agrupación que difiera errores o cambie el instante del checkpoint rompe el contrato.

P7 completa incluye parsear y recalcular. D pierde en las tres celdas de 1 MiB. Descomponer el tiempo con el objeto ya preparado como diagnóstico secundario. P8 conserva ventajas amplias frente a los procesos originales. Comparar también cada motor contra su propio serial para evitar confundir un arranque menos costoso con escalado paralelo.

## 5. Qué queda sin demostrar

No se ha recompilado B, C o D en este entorno ni se dispone del binario instalado de wheel11. El archivo pone a disposición los datos y las identidades. El intento histórico de perfil de instrucciones carecía de permiso. Es posible medir tiempo de pared, tiempo de hilo, contadores y costes de frontera sin cambiar la política del equipo. No se ha certificado ninguna mejora ni se ha alterado la selección de motor. El siguiente paso es [RP1](CAMPANA.md).
