# Desarrollo de Sigma en Rust

Esta rama contiene el producto nativo y sus pruebas. La especificación de alcance y el inventario están en [docs/PORT.md](docs/PORT.md). Conserva las operaciones originales, los tres perfiles y los formatos binarios. Mantén en Rust la API, los dos nombres de consola, el trabajador, la ejecución de pruebas y las herramientas propias de esta rama. No introduzcas adaptadores Python, FFI de producto ni ejecución de intérpretes para obtener resultados.

Lee [docs/VERIFICATION.md](docs/VERIFICATION.md) y ejecuta los controles del README. La batería de depuración deja tres pruebas para el perfil optimizado. No cierres una modificación de resultados sin ejecutar la batería completa en release. Mantén los datos de referencia independientes del productor. Registra diferencias, fallos y correcciones sin sustituir el valor esperado por la salida del candidato. Distingue compatibilidad funcional, consumo de recursos y tiempos.

Conserva las ramas históricas y sus experimentos. Sin Actions, cambios en main, integraciones globales, publicaciones de paquetes ni reescritura del historial. Esta rama tiene un árbol de producto independiente.
