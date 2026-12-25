# Sigma · Migración del núcleo a Rust y ABI C

**Estado** · Diseño de siete fases y 29 tareas. Hay pruebas de partida reproducibles sobre Python y una propuesta de 43 funciones C. El motor y los bindings nativos todavía están pendientes.

[Base inmutable db8d3848](https://github.com/alfredoVallejoM/sigma-framework/tree/db8d3848a1e0c43d69837d2d9385464c481193df) · Rama de ingeniería `engineering/rust-core` · La especificación, el artículo y las campañas científicas permanecen sin cambios.

## Cómo usar la campaña

| Documento | Para qué sirve |
|---|---|
| [Plan de ejecución](MIGRATION-PLAN.md) | Orden, dependencias, módulos, entregas y pruebas de las fases RUST-0 a RUST-6 |
| [Revisión del diseño](REVIEW.md) | Hallazgos, correcciones, resultados obtenidos y límites de la revisión |
| [Matriz de capacidades](CAPABILITY-MATRIX.md) | API central, consumidores, clientes, compatibilidad Python, CLI y empaquetado |
| [Contrato de conservación](COMPATIBILITY-CONTRACT.md) | Equivalencia byte a byte, estado, ejecución, verificadores e I/O |
| [Contrato de ABI](ABI.md) y [header candidato](design/sigma.h) y [cliente C](design/client.c) | Firmas, propiedad, errores, copias, callbacks, concurrencia y evolución |
| [Aceptación](ACCEPTANCE.md) | Cobertura, auditoría independiente por entrega, evidencia acumulativa y reversión |
| [Rendimiento](PERFORMANCE.md) | Comparación con el original, cliente Rust, C y Python nativo por carga real |

La primera tarea de implementación es **0.1**. Regenerar el inventario contra el checkout anclado, contrastarlo con el paquete instalado y fijar las decisiones de toolchain y objetivos. Conservar todo hallazgo abierto hasta su verificación. El plan de costes contiene umbrales propuestos que deben quedar fijados antes del piloto.

## Reproducción local

Desde la raíz del checkout de esta entrega, con Python 3.12 y herramientas C/C++. No requiere instalar el paquete ni lanzar el runner científico. Los scripts de referencia usan la biblioteca estándar y cargan expresamente el Python de la raíz. Ejecutarlos sobre la revisión de planificación o contra una copia verificada de la base con esta carpeta añadida. En el futuro usar un checkout separado si las fuentes originales cambian.

```sh
python3 -B docs/rust/checks/validate.py
python3 -B docs/rust/checks/validate.py --replay
```

El primer comando verifica la integridad del inventario y los recibos, el grafo, enlaces, cantidades y sintaxis del header y del cliente con los dos compiladores. El segundo reproduce además las cinco comprobaciones funcionales y coteja los resultados. Necesita permisos de creación de procesos, hilos y archivos temporales. Reservar al menos 1 GiB en la carpeta temporal para las rutas de archivos grandes. Los resúmenes de ejecución identifican el entorno y la selección de inputs. El comparador tolera diferencias de sistema, máquina y versión de Python para los metadatos de la base. El AST queda ligado a Python 3.12.

| Generador | Evidencia retenida |
|---|---|
| [inventory.py](checks/inventory.py) | [125 archivos inventariados](evidence/inventory.jsonl) |
| [baseline.py](checks/baseline.py) | [Vectores, rutas, negativos y huella de resultados](evidence/baseline.json) |
| [windows.py](checks/windows.py) | [Casos reproducibles de t y k](evidence/windows.csv) |
| [codecs.py](checks/codecs.py) | [Resultados por celda de codecs](evidence/codecs.json) |
| [contracts.py](checks/contracts.py) | [Casos operativos dirigidos](evidence/contracts.json) |
| [large_io.py](checks/large_io.py) | [Resultados por suite y tamaño](evidence/large_io.json) |

Los recibos y casos son de ingeniería. Las huellas facilitan la reproducción y detección de cambios. El comparador del port deberá confrontar resultados completos, no aprobar por coincidencia de totales. No reemplazar las expectativas por las producidas por el motor candidato.

**Alcance de publicación** · Sólo este directorio. La incorporación de los crates Rust, el cambio de motor predeterminado, la distribución de versiones y cualquier merge se evalúan por separado.
