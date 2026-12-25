Este módulo cgo envuelve los 43 símbolos del ABI instalado. Necesita `sigma.h`
en el include del compilador y `libsigma` en el enlace y búsqueda de bibliotecas.
Por ejemplo, el entorno de pruebas configura `CGO_CFLAGS=-I.../include` y
`CGO_LDFLAGS=-L.../lib`; no hay compilación del motor ni fallback desde el módulo.
Fijar `GOTOOLCHAIN=local` para impedir descargas implícitas de toolchain.

Cada constructor devuelve un propietario con `Close()` idempotente. Las copias
Go de un wrapper comparten el mismo estado de propietario, de modo que cerrar
una copia invalida todas sin duplicar la liberación. Usar `defer value.Close()`.
No hay finalizadores que puedan cerrar un recurso durante callbacks. `Close`
puede competir con llamadas en curso: impide préstamos nuevos, espera a terminar
las llamadas C y sus copias, y libera una sola vez. Los cierres de copias esperan
la misma liberación; un uso posterior devuelve `State`. `Cancellation.Request`
puede señalar operaciones activas aunque el cierre del token ya esté esperando.
Un callback no debe cerrar ni esperar el cierre de un propietario usado por su
propia llamada: ésta debe volver antes de que `Close` pueda terminar.
Fuentes y hashers conservan el uso exclusivo del ABI; modificar opciones exige
exclusividad fuera de operaciones. Contextos, resultados y opciones sin modificar
siguen los permisos compartidos del ABI.
Los errores conservan el código `Status`, comparable con `State`, `Cancelled`,
`Callback`, etc. Las consultas de resultado sólo copian datos congelados.

`ReaderNative`, `ReplayNative` y `CustomNative` reciben direcciones de funciones
C y `user` nativo prestados, nunca una función Go ni un puntero Go retenido por C.
Un puente cgo externo puede emplear `runtime/cgo.Handle` para su propio estado.
Debe contener panic/excepciones y conservar callbacks/user durante la vida
contractual. `BorrowTasks` sólo vale durante ese callback y en su hilo. No hay
adaptador implícito de `io.Reader` ni otra implementación de Sigma en Go.

Los tests requieren `SIGMA_KAT_DIR` con los tres KAT originales extraídos por
`tools/rust_ffi_client_fixtures.py`. La ausencia del corpus produce error, no un
skip que pudiera aparentar intercambio externo. Compilar y ejecutar mediante
`.sigma-runtime/rust/run-limited`; `go test` también compila C mediante cgo.
Go 1.20 es el mínimo de lenguaje declarado, sin dependencias externas.

El lote Linux x86_64 con Go 1.27.5 y cgo pasó dos tests y los tres subtests KAT,
con enlace dinámico a la instalación preservada. El recibo de las fuentes y el
binario de prueba está en `docs/rust-implementation/wrappers-validation.json`.
Las pruebas ampliadas y otras plataformas requieren sus propios recibos.

La ampliación `cmd/conformance` pasó 384 casos, los 48 negativos originales y
las combinaciones por suite con la lib2 preservada. Emplea este paquete cgo
real y almacenamiento C para callbacks; el callback de tareas fija su hilo
durante la vista prestada. El comparador común verifica todos los campos
públicos contra el corpus autenticado. `go test -p 1 ./...` también pasó contra
esa biblioteca. Recibo de desarrollo y alcance exacto:
`docs/rust-implementation/wrappers-conformance-validation.json`.

`example_test.go` muestra la cancelación de `context.Context` mediante un token
nativo, deteniendo y uniendo la goroutine de traducción antes de liberar el token.
`TestConsumerContextCancellationDuringClose` comprueba ese patrón con una llamada
C detenida por canales, incluso con `Close` pendiente. El detector Go cubre el
estado Go y los puentes; no instrumenta el interior de la biblioteca Rust instalada.
