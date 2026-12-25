# Revisión del borrador y evidencia de partida

**Objeto revisado** · Propuesta de migración de SigmaHash a Rust con ABI C. Se mantiene la arquitectura central y se completan contratos, pruebas, precedencias y controles de cambio. El diseño no implica autorización de publicación ni validación de una nueva construcción criptográfica.

## Identidad de la base

La rama de partida es [paper/sigma-unlimited, db8d3848](https://github.com/alfredoVallejoM/sigma-framework/tree/db8d3848a1e0c43d69837d2d9385464c481193df). Árbol Git `4ca8d5a66d0edcd0163bdbeaf9bdf049668d4adb`. En la consulta de GitHub, los árboles de sigma, reference, tests, specification, scripts y experiments son idénticos a los de `paper/sigma-automatic` en `8736a6fa`. La rama unlimited añade el contexto de ejecución y documentación posterior. El núcleo de `paper/sigma` en `7f4e99ed` es distinto. Por eso se fija el commit completo de unlimited, sin mezclar árboles.

La instrucción raíz [AGENTS.md](../../AGENTS.md) y [el plan científico](../SIGMA-PAPER-PLAN.md) corresponden al trabajo del artículo. El port quedó fuera de sus requisitos de cierre. Esta planificación de ingeniería es independiente y se aloja en otra rama por petición específica. No se altera aquella cola, sus resultados ni sus autorizaciones. Consultar [el cierre de ejecución](../paper-unlimited-execution.md) para interpretar la cronología de los README anteriores.

## Resultado de la revisión del diseño

| Hallazgo | Evidencia inspeccionada | Corrección incorporada y verificación futura |
|---|---|---|
| 01 · Se confundían tamaño del estado y salida transportable | `outputs/digest.py`, `binding/types.py` | Longitud variable del digest, consulta de tamaño sobre resultado propietario. Copia repetible, incluidas ventanas de 2 a 4 estados. |
| 02 · Se contaban los exports de raíz como toda la superficie | `sigma/__init__.py` y consumidores reales en [inventario](evidence/inventory.jsonl) | Once exports centrales más submódulos, tareas, tipos, CLI y puente privado. Importar y probar el cliente instalado. |
| 03 · Los tres KAT históricos cubren sólo t=2, k=2 | `tests/vectors/test_sigma_vectors.py`, `experiments/conformity.py` | Separar los KAT, C1/C2 y la cobertura completa de las formas legales de ventana. |
| 04 · No todo el Python original es un oráculo independiente | `reference/sigma_reference.py` y `experiments/conformity.py` | Conservar tres papeles. Referencia independiente para cálculos, Python original para contratos operativos y consumidor externo para verificar el paquete. El generador de casos usa también tipos de sigma. |
| 05 · El núcleo necesita fuentes y cancelación antes de la fase de I/O | `binding/prepare.py`, `rounds/trajectory.py`, `rounds/framing.py` | Introducir el contrato de replay y la fuente de bytes en 1.4. Dos pasadas en preparación y otra al iniciar. Verificar identidad y errores en cada una. |
| 06 · El coste de P5 no mide la ruta por defecto de archivo | `experiments/performance.py`, `sources/io.py`, `sources/canonical.py` | P5 y archivo con snapshot tienen celdas distintas. En mmap se comprueba la copia privada aunque se desactive el snapshot exterior. |
| 07 · Checkpoint y finalize tienen efectos distintos al cancelar | `sources/incremental.py` | Probar que una cancelación de checkpoint deja utilizable el prefijo, mientras que iniciar finalize consume la instancia. |
| 08 · Los límites del spool no tienen una única política | `sources/canonical.py` | Con máximo positivo menor que la RAM, el lector recorta y Hasher rechaza. Cero implica entrada vacía. Probar ambos lados del umbral. |
| 09 · Los backends externos tienen una comprobación adicional | `backends/branches.py` | Conservar el recálculo de validación para extensiones. El pool nativo se reutiliza por evaluación y se cierra al terminar. Mantener procesos reales. |
| 10 · Un cursor XOF nativo puede cambiar los recuentos sin cambiar el wire | `crypto/primitives.py` y `tests/unit/test_instrumentation.py` | Conservar vista compatible y etiquetar medición física. En el caso de lectura 1+100 del test actual, el contador Python observa dos expansiones y 192 bytes producidos. |
| 11 · El perfilador mira los nombres de funciones del intérprete | `experiments/performance.py::_PhaseProfile` | Instrumentar fases en el núcleo. Una fase sin observación nativa queda sin dato. Separa rendimiento normal y diagnóstico. |
| 12 · Las importaciones internas y las pruebas de paquete exigen adaptación | `experiments/construction.py`, `experiments/dependency.py`, `scripts/validate_project.py` | Inventariar helpers privados, mantener los consumidores históricos y añadir pruebas de instalación nativa sin checkout. |
| 13 · Verificación e inspección se podían confundir en otros lenguajes | `api.py` y `outputs/digest.py` | Separar sintaxis, comparación preparada y verificación completa con contexto esperado. La comparación completa del envelope incluye el binding adicional. |
| 14 · El umbral del parser genérico y la suite no coinciden | `binding/types.py` y `spec/context.py` | Preservar cada límite en su nivel. Probar aisladamente valores admitidos por el tipo general y rechazados por la cabecera de suite. |
| 15 · Existen dos utilidades llamadas domain_tag | `spec/encoding.py` y `crypto/primitives.py` | El nombre por sí solo no determina la semántica. Preservar las rutas y comparar los prefijos efectivos observados. |
| 16 · Una frontera FFI no puede ofrecer garantías incondicionales | [ABI](ABI.md) | Especificar propietario, duración, reentrada, tamaños y códigos de error. Separar sintaxis de header, enlace, ejecución y compatibilidad a lo largo del tiempo. |
| 17 · La cifra teórica de velocidad carecía de perfil de la librería | `crypto/primitives.py` y `experiments/plan.json` | Eliminarla de los criterios. Comparar cuatro clientes por celda, incluyendo C para distinguir el coste conjunto de frontera y cliente. |

## Trabajo efectivamente ejecutado en esta preparación

Se recuperaron y cotejaron 125 archivos con los identificadores de blob del árbol remoto. El inventario propio incluye 116 fuentes Python en seis directorios y nueve entradas adicionales. Su selección es específica de esta revisión y difiere del manifiesto histórico de ingeniería, aunque ambos indiquen 125. El análisis sintáctico identifica 38 archivos de núcleo y 52 de tests con 356 declaraciones de funciones de prueba. Éste es un recuento estático, previo a parametrización. No equivale al número de pruebas ejecutadas con pytest.

| Comprobación | Resultado local | Límite de interpretación |
|---|---|---|
| Dos funciones existentes de test_sigma_vectors | Tres casos de wire histórico y sus intermedios conformes | Todos usan t=2, k=2 |
| [Referencia y rutas](evidence/baseline.json) | 102 casos, 814 rutas coincidentes y 48 negativos conformes | Semillas propias de ingeniería. En bytes se comparan 25 grupos de intermedios. El resto de rutas comprueba el digest. |
| [Formas de ventana](evidence/windows.csv) | 279 combinaciones verificadas, con 93 por suite | Un ejemplo por forma. Sirve para cobertura y no estima su frecuencia. |
| [Codecs](evidence/codecs.json) | 48 celdas y 12 288 veredictos de conformidad. 820 entradas aceptadas y recodificadas canónicamente. | Los cambios de valor pueden codificar otro objeto válido. El contrato de estas celdas no exige rechazo universal. |
| [Casos grandes](evidence/large_io.json) | Tres suites × dos tamaños × dos rutas. Igualdad en cada par. DeepVector a 256 MiB produjo t=32, k=4 y 35 transiciones. | Datos sintéticos deterministas de tamaño real. Las dos rutas comparten núcleo Python. No se midió velocidad. |
| [Contratos dirigidos](evidence/contracts.json) | Tres suites conformes en los casos ejecutados de contexto, auditoría, archivos, spool, checkpoint, límites y cancelación | No agota intercalados concurrentes ni comportamientos de otros sistemas operativos. |
| Header y cliente candidatos | Comprobación sintáctica C11 y C++17 con GCC/G++ 14.2.0 y advertencias como errores | Sin binario Rust que enlazar, sin prueba de interoperabilidad en ejecución. |

En C1 se recorrieron 25 formas distintas en Wide, 30 en Deep y 29 en DeepVector con estas semillas. Los 102 casos tienen tamaño máximo de 1 MiB + 1 byte. El CSV complementario fija una receta de entrada para cada una de las 279 formas, incluidas las ya observadas en C1. Los casos grandes complementan la dimensión de tamaño. No sumar unos recuentos a otros como si fueran observaciones independientes.

La lectura fue estática por AST sobre el conjunto indicado y manual sobre los contratos y caminos descritos. Las verificaciones de comportamiento usaron CPython 3.12.16 en Linux x86_64. Se invocaron directamente las dos funciones de vectores, los helpers de conformidad y los scripts adicionales de esta carpeta. No estaba disponible pytest en el entorno de revisión. No se ejecutó el gate completo histórico, no se reprodujo el estudio ni se implementó el motor Rust. Falta la revisión independiente de cada futura fase. Ninguna evidencia local implica garantías de seguridad criptográfica o aptitud de producción.

## Revisión del verificador del plan

Se ensayó la ruta de comprobación estructural en una copia desechable del árbol de revisión. Se introdujeron por separado una dependencia de una tarea consigo misma, una combinación de ventana duplicada que dejaba otra ausente, un cambio del origen Python, un enlace local inexistente, un nombre de función C duplicado, un total de rutas incorrecto y una edición de la documentación sin actualizar el manifiesto. El comprobador rechazó cada alteración. El manifiesto detecta cambios respecto de los bytes fijados en Git. No es una firma de autoría ni demuestra la corrección del futuro port.
