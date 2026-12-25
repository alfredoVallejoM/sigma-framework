# Sigma en Rust

Biblioteca, línea de comandos, ejecutor multiproceso y pruebas de compatibilidad para Sigma-Wide, Sigma-Deep y Sigma-DeepVector. Esta rama se consume directamente con Cargo. No contiene un paquete Python, un cargador dinámico de Sigma ni una interfaz FFI de producto.

## Compilación y uso

La versión fijada es Rust 1.99.0. El primer uso de Cargo necesita obtener las dependencias de `Cargo.lock` o disponer de ellas en la caché.

```sh
cargo build --locked --release --workspace
cargo run --locked --release -p sigma-core --example native
cargo doc --locked --workspace --no-deps
```

Para usar la biblioteca desde otro proyecto, añade `sigma-core = { path = "../sigma-framework/crates/sigma-core" }` a la sección `[dependencies]`, ajustando la ruta a este checkout. El ejemplo [native.rs](crates/sigma-core/examples/native.rs) combina la entrada directa, la serialización, la verificación, el procesamiento por bloques y un punto de control.

```rust
use sigma_core::{Context, Result, Suite, hash_bytes, verify_bytes};

fn main() -> Result<()> {
    let context = Context::for_suite(Suite::Deep, b"", b"", b"documento")?;
    let message = b"contenido";
    let evidence = hash_bytes(&context, message, None, None)?;
    assert!(verify_bytes(message, &evidence, &context)?);
    Ok(())
}
```

La ruta para un mensaje prestado es `SliceSource`. Las entradas que necesitan conservar sus propios datos admiten `BytesSource`. Para observar la trayectoria completa usa `evaluate` o `evaluate_bytes` con `retain_trace = true`. La interfaz de archivos recibe `FileOptions`. La de lectores e incremental permite limitar el almacenamiento temporal mediante `SourcePolicy`.

El binario `sigmahash` conserva el nombre instalado por el paquete original. `sigma` ejecuta la misma implementación. Estos comandos requieren una ruta de salida nueva.

```sh
printf 'contenido' > mensaje.bin
target/release/sigmahash hash mensaje.bin --suite deep --output evidencia.bin
target/release/sigmahash inspect evidencia.bin
target/release/sigmahash verify mensaje.bin evidencia.bin --suite deep --salt '' --challenge '' --application-context ''
```

La inspección solo valida la estructura. La verificación exige el contexto esperado y devuelve 0 si coincide, 1 si discrepa y 2 ante un error de argumentos o ejecución. Para tareas Deep con procesos, pasa a `ProcessDeepBranchBackend::new` el número de trabajadores y la ruta al binario `sigma-worker` de la misma compilación. Se comprueba su identidad al iniciar.

## Verificación

```sh
cargo fmt --all -- --check
cargo clippy --locked --workspace --all-targets -- -D warnings
cargo test --locked --workspace --no-fail-fast
cargo test --locked --workspace --release --no-fail-fast
```

La ejecución optimizada es obligatoria para recorrer todos los casos grandes y la batería completa de la CLI. Requiere espacio temporal para el mensaje de 256 MiB y sus copias de trabajo. Los casos con procesos usan los ejecutables del propio árbol de Cargo. Las pruebas de procesos en Linux emplean `/proc`, y las pruebas Unix de terminación usan pequeños procesos de prueba del sistema.

- [Correspondencia con los 38 módulos originales](docs/PORT.md)
- [Pruebas, mediciones y limitaciones](docs/VERIFICATION.md)
- [Reproducción nativa del corpus](crates/sigma-cli/tests/reference.rs)

## Procedencia

Esta rama independiente de trabajo conserva los tres crates nativos, sus pruebas y los datos de referencia de [dc18e0e](https://github.com/alfredoVallejoM/sigma-framework/tree/dc18e0e4fd17d2f84bf086203644e0a1fe714732). El contrato funcional procede del [paquete sigma original](https://github.com/alfredoVallejoM/sigma-framework/tree/db8d3848a1e0c43d69837d2d9385464c481193df/sigma) y de su entrada de consola. El resto del proyecto de investigación continúa en las ramas originales. Esta rama contiene una selección del árbol de origen. Integrarla entera sobre la rama de investigación eliminaría archivos ajenos al producto.

Licencia [AGPL-3.0-or-later](LICENSE).
