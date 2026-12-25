El contrato sellado permite compartir una opción sin modificarla entre
operaciones: `docs/rust/ABI.md` exige modificar fuera de las operaciones, y
responsabiliza al usuario de sincronizar el estado de un callback compartido.
Añadir exclusividad de lectura al handle reduciría ese permiso. `RefCell`
modifica un contador no atómico incluso para adquirir un préstamo compartido;
por eso la antigua ruta `Mutable::read` no servía para snapshots concurrentes.

`OptionsHandle` ahora posee `Mutex<Option<Options>>`, separado de
`Mutable<HasherState>`. Cada snapshot bloquea sólo mientras clona las opciones.
La guarda se libera antes de resolver el backend, evaluar o llamar callbacks.
Los snapshots concurrentes no fallan con un `STATE` espurio por contender entre
sí. Los setters usan `try_lock`, retiran temporalmente el valor y lo restauran
tras un retorno normal, incluido un error de validación. Un unwind deja `None`,
que conserva el estado inutilizable aun si se limpia el poison advisory del
mutex. Liberar el objeto sigue permitido. No se añadió `unsafe impl Send/Sync`
a fuentes, hashers ni callbacks.

La [documentación primaria de Mutex](https://doc.rust-lang.org/std/sync/struct.Mutex.html)
define el acceso mediante guardas RAII y aclara que su poison es advisory; el
estado `None` evita depender exclusivamente de esa detección. El test de
concurrencia comparte un puntero FFI prestado durante un scope que une ocho
hilos, sin setters ni free simultáneos. Cada hilo realiza 128 snapshots y no
desreferencia callback/user. El test de setters comprueba error normal sin
consumo y poison permanente tras unwind, también después de `clear_poison`.

El bloqueo no abarca callbacks y no cambia la exclusividad de fuentes o hashers.
Las opciones copiadas por Hasher sobreviven a la liberación de su handle de
origen. La captura del resultado se transfiere mediante
`CaptureScope::into_records`, sin duplicar los bytes capturados.

El agente raíz ejecuta la compilación y los tests coordinados. Esta nota describe
el cambio y su contrato; no convierte la inspección del autor en una revisión
independiente ni reemplaza los recibos de ejecución del agente raíz.
