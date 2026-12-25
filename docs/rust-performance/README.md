# Sigma · Recuperación del rendimiento del núcleo Rust

**25 de diciembre de 2026 · Se mantiene Python como referencia. El rendimiento del candidato sigue pendiente.** Inicio de trabajo en [RP1.1](CAMPANA.md). No reiniciar el port de 29 tareas ni modificar su acta histórica.

| Documento | Para qué sirve |
|---|---|
| [Diagnóstico y causas pendientes](DIAGNOSTICO.md) | Revisión de planificación, trazado por código, datos de las 74 configuraciones, perfiles nuevos y límites de la atribución |
| [Campaña de implementación](CAMPANA.md) | Seis fases RP0–RP5, tareas, dependencias, cambios candidatos, casos que los pueden invalidar y auditoría |
| [Protocolo de acreditación](PROTOCOLO.md) | Mediciones pareadas, siete clientes, dos equipos, recursos, umbrales propuestos y casos de uso prolongado |
| [Tabla reproducible por celda](baseline.csv) | Cuatro medianas en ms, CPU/tiempo real, RSS, cocientes, diferencias, intervalos y carácter descriptivo o primario |
| [Perfil A en memoria](reference-profile.json) y [perfil A de archivos](reference-files.json) | Quince observaciones exploratorias nuevas con equivalencia exacta. No comparar sus tiempos con los de otra máquina |
| [Estado del port](../rust-implementation/STATUS.json) y [revisión de Linux](../rust-implementation/native10-final-linux-review.md) | Alcance de la aceptación funcional, separación del veredicto de coste y limitaciones heredadas |

## Decisión

D tarda más que A en 36 de 74 estimaciones puntuales. B pierde en 23. De las seis comparaciones primarias entre A y D, cuatro son regresiones materiales y dos son inciertas. El objetivo está abierto. Evitar que una reducción de memoria se presente como ganancia de tiempo, que se mida sólo un método rápido o que una ganancia de un backend oculte una pérdida de otro.

El siguiente trabajo es instalar y acreditar las cuatro referencias en H1, medir los costes por fase sobre tamaños grandes y contar el trabajo del binding. El candidato integrado debe proteger los casos ya rápidos y recuperar las rutas afectadas. Sólo se podrá valorar la sustitución tras verificar equivalencia, recursos, consumidores, costes y retorno.

## Procedimiento local desde la raíz de la rama

Las herramientas añadidas utilizan la biblioteca estándar de Python. El archivo comprimido está en la rama base, no se duplica. Escribir mediciones y salidas fuera del checkout. Usar un directorio de trabajo nuevo.

```bash
set -eu
OUT="$(mktemp -d)"
RAW=docs/rust-implementation/evidence/native10-final-cost-raw-20261225-1.tar.gz
python3 -B tools/sigma_perf_replay.py "$RAW" > "$OUT/baseline.csv"
cmp "$OUT/baseline.csv" docs/rust-performance/baseline.csv
python3 -B tests/performance/test_sigma_perf_guard.py -v
python3 -B tools/sigma_perf_guard.py H1 > "$OUT/H1.plan.jsonl"
python3 -B tools/sigma_perf_guard.py H2 > "$OUT/H2.plan.jsonl"
wc -l "$OUT/"*.plan.jsonl
sha256sum "$OUT/"*.plan.jsonl
printf '%s\n' "$OUT"
```

En CPython 3.12.16 sobre Linux se han generado 3.108 bloques por host. Huellas SHA-256 de los dos planes con final de línea LF.

| Host | SHA-256 |
|---|---|
| H1 | `f29c179152ad599c7ea4e436a3034bd409a2d1ae4aebeab3e6c935aae6f9d85f` |
| H2 | `ab9975a21453c112e9f2d122815646ee2469af44c8f20f6c62e54dd894ee0e0e` |

Para reproducir el diagnóstico de A con el árbol original en la raíz y espacio temporal para los archivos grandes, usar el mismo `OUT` y `RAW`. El programa comprueba las huellas del código y los bytes esperados. Los tiempos dependen del entorno.

```bash
python3 -I -B tools/sigma_perf_reference.py "$RAW" . > "$OUT/reference-profile.json"
python3 -I -B tools/sigma_perf_reference.py "$RAW" . --files > "$OUT/reference-files.json"
```

Para observar P7, `PY_D0` debe identificar el intérprete aislado con la distribución wheel11 instalada y su biblioteca acreditada. El script usa el perfil de llamadas Python en 120 evidencias, sin estimar latencias. Para D1 usar el intérprete y la identidad de la nueva compilación revisada.

```bash
LIB0=9f4eead3d9a0a25e061f9cee616c818cc2a6caaa38475c8b68f9bbca76f3ba8b
"$PY_D0" -I -B tools/sigma_perf_projection.py "$RAW" "$LIB0" > "$OUT/projection-D0.json"
```

Una vez completado RP4.1 y reunidas las observaciones reales de cada equipo en el formato del [protocolo](PROTOCOLO.md), aplicar el control a los datos conservados.

```bash
for host in H1 H2
do
    status=0
    python3 -B tools/sigma_perf_guard.py "$host" --measurements "$OUT/$host.results.jsonl" > "$OUT/$host.review.json" || status=$?
    printf '%s\n' "$status" > "$OUT/$host.exit"
done
```

Ejecutar cada evaluación aunque la otra haya sido bloqueada y guardar ambos códigos de salida. El control interpreta medidas ya recogidas. Faltan el exportador de siete clientes, la adquisición nueva y la revisión independiente de equivalencia y recursos.

## Alcance de lo entregado

- Se han reproducido el expediente de tiempos anterior y su CSV, los intervalos y los recuentos lógicos. Se ha perfilado la referencia A y se han comprometido sus salidas de diagnóstico.
- Se han probado el planificador y el control estadístico con ocho pruebas de infraestructura, incluido el rechazo de una degradación aislada. Las entradas sintéticas de esas pruebas nunca cuentan como mediciones de Sigma.
- La sonda de proyección requiere el paquete nativo instalado. El entorno de esta revisión no dispone del compilador Rust ni de wheel11. La confirmación de los recuentos en D permanece abierta.
- El conjunto de siete clientes, las 43.512 observaciones y las pruebas de uso prolongado son trabajo programado. Ninguna mejora se declara verificada. No se han modificado el código de producto, el motor predeterminado, el plan científico ni los registros de aceptación anteriores.
