# Decisiones de implementación del port Rust

Fecha: 25 de diciembre de 2026, Europe/Madrid. Plan recibido:
`a9ea0bf16e8a772f2d5bd6277cb69ba8f082e5a9`, rama `engineering/rust-core`.
Trabajo aislado en `engineering/rust-core-implementation`. No se modifica main.

## Congelación y alcance · RUST-0.1

- Base original: `db8d3848a1e0c43d69837d2d9385464c481193df`. El inventario original
  de 125 archivos se regenera sin cambios. `tools/rust_freeze.py` comprueba cada
  blob frente a ese commit, además de hashes, exports y firmas en ejecución de
  38 módulos en checkout e instalación limpia. Evidencia: [freeze.json](evidence/freeze.json).
- La referencia Python instalada está en un venv privado, sin reemplazar el
  paquete del usuario. Python 3.12.3 constituye otro entorno respecto de los
  recibos de planificación originales de Python 3.12.16.
- Dos diagnósticos del comprobador se conservan: [primero](evidence/freeze-attempt1.json)
  y [segundo](evidence/freeze-attempt2.json). Se trasladó el helper desde el conjunto
  inventariado a `tools/`; se omiten únicamente las direcciones por proceso del
  backend serial sin estado al comparar firmas. No se modificaron fuentes ni
  expectativas originales para conseguir coincidencia.
- El objetivo es equivalencia funcional, interoperabilidad y distribución nativa.
  Los oráculos y las campañas científicas permanecen separados. No se ejecutan
  adquisiciones históricas, investigación de debilidades o dureza de primitivas,
  ni cambios de parámetros o algoritmos.
- Los siete consumidores experimentales con importación directa, los imports por
  cadena del cliente de empaquetado y los hooks/monkeypatch están clasificados por
  la matriz original. Los controles del artículo conservan su entorno congelado.
  El puente privado de investigación se valida en RUST-5.2; su inventario estático
  no acredita por sí solo esa integración.
- Licencia del paquete: AGPL-3.0-or-later. Las primitivas se delegan a RustCrypto
  establecido, con versiones exactas y Cargo.lock; no se implementan algoritmos
  criptográficos propios. Revisar y conservar licencias de dependencias en los
  artefactos de distribución.
- Se conserva la versión Python `3.0.0a1`; su representación SemVer Cargo es
  `3.0.0-alpha.1`. Las versiones de wire/contexto/digest/evidencia siguen en 3;
  la futura ABI tiene su eje propio 1.0. No se publica ninguna versión ahora.
- Toolchain fijada: Rust/Cargo **1.99.0**, edición 2024, rustfmt y Clippy.
  La denominación exacta se instaló y verificó bajo el límite antes de compilar el
  workspace. Registrar hashes y versiones efectivos para cada entrega.
- Única plataforma ejecutada en este ordenador: **Linux x86_64 GNU**. Otras
  arquitecturas, Windows y macOS no están acreditados. No atribuirles un PASS
  por compilación condicional, declaración de tipos o inspección del código.

## Recursos y paralelismo

Orden explícita del usuario: compilación máxima de **2000000000 bytes**, compartida
entre todos los subagentes. Se usa una slice de systemd y un servicio fijo con
exclusión global. Memoria efectiva observada: 1999998976 bytes, redondeo hacia
abajo del kernel; swap cero. Se verifican servicio y slice antes de ejecutar.

Todas las compilaciones pasan por `cargo-limited`; los comandos C y los checks
que lanzan compiladores pasan por `run-limited`. No se admiten alternativas sin
límite. Cargo usa un trabajo, sin incremental ni información de depuración
dev/test. Desarrollo y revisión sí avanzan en paralelo. No hay topes de CPU o reloj.
La prueba mínima compiló, enlazó y ejecutó un test dentro del cgroup. El pico fue
267939840 bytes. No se forzó OOM ni se ensayó la caída del cliente.

## Comparador y estudio de coste · RUST-0.3

El comparador identifica caso, clase, procedencia y motor. Conserva el primer
desacuerdo y rechaza respuestas diferentes, omitidas, repetidas o de otro motor.
Las expectativas completas proceden de la base o referencia independientes;
el candidato nunca genera sus propias expectativas.

Se adoptan antes del piloto las cantidades y criterios propuestos en el
[protocolo sellado](../rust/PERFORMANCE.md), sin cambiarlo:

- Cuatro clientes: Python congelado, Rust directo, C y Python nativo instalado.
  La matriz principal tiene 1030 bloques por cliente, 4120 en total. Verificar bytes
  antes de cronometrar. Las muestras del artículo no son controles de este estudio.
- Familia primaria: las seis celdas P1 de 1 y 64 MiB en las tres suites. Media
  geométrica de razones A/D por bloque, intervalos percentiles pareados con 50000
  réplicas y Bonferroni para nivel familiar del 95 %. Declarar su aproximación.
- Mejora por celda sólo con intervalo íntegramente por encima de 1; sustancial
  sólo con límite inferior mayor que 1,25. Límite superior menor que 0,95 indica
  regresión material. No inferir mejora general a partir de algunas celdas.
- P5, P6 y archivo público con cinco repeticiones se informan individualmente y
  mediante rangos descriptivos. Ninguna discrepancia, error o muestra ausente se
  convierte en ejecución rápida o se sustituye selectivamente.
- El piloto calibra lotes a aproximadamente 100 ms y fija iteraciones 1…8192;
  es una regla de calibración, no un límite de tiempo de la campaña. Congelar
  semilla, orden, inputs, binarios optimizados y cuotas antes de adquirir los datos.
- Medir y publicar las cuatro rutas completas, recursos y condiciones. Si se
  requiere revisar el diseño por inviabilidad, documentarlo antes de adquirir.
  La corrección funcional y la decisión de cambiar el motor predeterminado son
  distintas. No se anticipa aceleración ni se exige inventarla para cerrar el port.

El piloto y la comparación final todavía no se han ejecutado. Ninguna decisión de
esta acta los acredita. Cada fase requiere revisión independiente del candidato
según [ACCEPTANCE.md](../rust/ACCEPTANCE.md), con hallazgos y evidencia conservados.

## Precisiones de interoperabilidad e instrumentación

La reproducción aislada conserva la salida de los checks originales. La base
sellada usó Python 3.12.16 y este host usa 3.12.3: sólo ese metadato se registra
por separado al comparar `baseline.json`. La huella wire, los casos, conteos y
todos los resultados funcionales se comparan sin normalización. El primer intento
que comparó también ese metadato se conserva; el segundo completa los tres checks.

El helper Rust `sample_uniform` admite límites `u64` y usa `u128` para representar
su rango completo. Las suites registradas y slots usan esos límites. El helper
Python público admite enteros arbitrarios; RUST-5 debe conservar ese contrato en
la capa Python usando el lector nativo, sin exigir enteros arbitrarios al wire ni
afirmar ya acreditada esa superficie. No se altera el algoritmo registrado.

El productor de conformidad usa `serde_json` 1.0.157 como dependencia de desarrollo,
con versión exacta y lockfile. Su API se comprobó en la
[documentación del proveedor](https://docs.rs/serde_json/1.0.157/serde_json/).
Las cuotas de captura Rust son límites operacionales: agotarlas debe conservar
`LimitExceeded`, incluso si el error se produce al validar un documento válido.
