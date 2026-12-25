Los clientes reales están en `crates/sigma-ffi/tests/c/ownership.c` y
`ownership.cpp`. El segundo incluye el mismo cuerpo para comprobar la interfaz
desde C++17 sin mantener dos baterías que puedan divergir. Sólo incluyen el
header público `crates/sigma-ffi/include/sigma.h`; no declaran símbolos privados,
no implementan primitivas y no arrancan Python.

La batería cubre descubrimiento, consultas y copias con centinelas, valores NUL,
errores de puntero y de rango sin desreferenciar entradas inválidas, copia de
componentes de contexto y fuentes, resultados independientes de sus propietarios,
inspección sin procedencia evaluada, TRACE/COUNTS/CAPTURE/AUDIT, lectura parcial,
consumo único, cancelación previa, replay exacto, callbacks fallidos, lotes Tasks
inválidos aunque se ignore el error, opciones liberadas antes de usar el Hasher,
checkpoint provisional y finalización única. El archivo se crea exclusivamente
en el directorio de trabajo y se elimina; la ruta POSIX contiene un byte no UTF-8.
Ejecutar cada cliente desde un directorio temporal privado y vacío.

`tools/rust_ffi_client_fixtures.py` extrae tres KAT originales del corpus congelado.
Valida catálogo, contextos, mensajes, expectativas y fuentes originales. Produce
contexto, mensaje y digest por suite, más sus identidades en `manifest.json`.
El cliente recibe esa carpeta como único argumento y compara el wire completo
con el digest externo; el hash sólo recibe mensaje y contexto. La extracción ya
produjo nueve archivos y 4.808 bytes en
`.sigma-runtime/rust/artifacts/ffi-integration-20261225/c-kat`.

El lote coordinado compilará dos idiomas y dos enlaces, con C11/C++17 y
`-Wall -Wextra -Wpedantic -Werror`. Cada compilador debe ejecutarse únicamente
mediante `.sigma-runtime/rust/run-limited`. El include y la biblioteca se copian
a una instalación privada; conservar SHA256 del header, biblioteca y ejecutable.
El cliente dinámico usa esa `libsigma.so` instalada; el estático enlaza
`libsigma.a` y las bibliotecas de sistema que requiera el enlazador. Ambos se
ejecutan con los tres KAT y sin Python en PATH. No usar `-fsyntax-only` como
sustituto de enlazar y ejecutar.

La versión sin argumento ejecuta los contratos de ownership y errores y anuncia
expresamente que no se pidieron KAT externos. No acredita intercambio externo.
La aceptación requiere el argumento del corpus y retorno cero en las cuatro
combinaciones. Los callbacks C de backend de esta batería prueban errores y
ownership, sin construir un proveedor alternativo; el backend correcto y su
validación de valores tienen pruebas nativas separadas.

Estado al preparar esta nota: fuentes y corpus listos; compilación y ejecución
C/C++ pendientes del turno coordinado del agente raíz. No se afirma todavía
aceptación ABI, cobertura de plataformas ni ejecución propia de esos clientes.
