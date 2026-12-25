`include/sigma.hpp` es una capa C++17 sobre los 43 símbolos de `sigma.h`.
Los handles propietarios son movibles y no copiables; sus destructores llaman
al `free` correspondiente y `close()` es idempotente. Las copias de resultados
devuelven bytes propios. Los estados de error se conservan en `sigma::Error`.
No se ejecuta Python, no se implementan algoritmos y no existe fallback.

El usuario instala `sigma.h`, `sigma.hpp` y `libsigma` en su entorno de include y
enlace. El test `tests/ownership.cpp` recibe la carpeta de los tres KAT congelados.
Compilar con C++17, advertencias como errores y la biblioteca instalada. Toda
compilación en este repositorio debe pasar por `.sigma-runtime/rust/run-limited`.

Reader, replay y backend custom aceptan callbacks C tipados prestados. Sus
funciones y `user` deben vivir hasta liberar la última fuente/opción y los
hashers que heredaron el backend. El callback debe capturar cualquier excepción
antes de volver por C; los métodos de `TaskBatch` pueden lanzar `sigma::Error`.
`TaskBatch` es una vista prestada válida sólo durante el callback y en ese hilo.
Las reglas de concurrencia y cancelación son exactamente las del ABI.

El lote Linux x86_64 enlazado dinámicamente pasó los tres KAT y las pruebas de
ownership, checkpoint y errores. El recibo y los binarios preservados constan en
`docs/rust-implementation/wrappers-validation.json`. Las pruebas ampliadas y las
otras plataformas requieren sus propios recibos.

La ampliación funcional contra lib2 preservada pasó 384 casos (tres KAT, 102
entradas y 279 ventanas), los 48 negativos originales y las combinaciones de
fuentes/backends por suite. `conformance/cpp/producer.cpp` usa esta capa RAII
real; `tools/rust_wrapper_conformance.py` compara sus bytes con las expectativas
originales sin entregarlas al motor. Recibo de desarrollo y alcance exacto:
`docs/rust-implementation/wrappers-conformance-validation.json`.
