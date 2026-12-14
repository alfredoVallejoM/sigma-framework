# Reproducción de Sigma y estado de la campaña

Esta guía conserva el corte original `7f4e99e`, sus comandos y su gate de 637
pruebas. La rama posterior `paper/sigma-performance` tiene fuentes distintas y
un [gate de 689 pruebas](paper-performance-review.md); sus comandos y su recibo
actual están en el [README](../README.md). Ningún gate de ingeniería autoriza
reanudar el piloto terminal ni mezclar identidades de fuente.

Estado registrado el 14 de diciembre de 2026: S1/S2 superaron el gate integrado
de ingeniería de 637 pruebas. S3 está **bloqueado**: se conservaron 301 bloques
completos del piloto y se canceló su fixture de reporting al alcanzar el margen
de parada del techo de 20 minutos de CPU. No se inició adquisición confirmatoria
ni existe una proyección completa aprobada. Estos datos piloto no son resultados
confirmatorios del artículo. El STAT histórico sigue retenido.

Esta guía documenta comandos; no autoriza volver a ejecutarlos sobre la campaña
agotada, cambiar sus semillas, borrar su ledger o abrir otro workspace para
reiniciar la contabilidad. Una nueva asignación de presupuesto o un cambio de
diseño necesita autorización explícita.

## Biblioteca normal y material de investigación

La distribución instalable `sigma-framework==3.0.0a1` requiere Python >=3.10 y
contiene `sigma` y su CLI `sigmahash`, sin dependencias externas de ejecución.
El wheel y el sdist de biblioteca excluyen los ejecutores y datasets de estudio.
La instalación aislada y las tres suites se validaron en el gate registrado en
`/tmp/sigma-s1-s2-integrated-gate.json`; sus directorios de build eran temporales,
por lo que ese reporte no sustituye una entrega persistente de artefactos.

Ejemplo de instalación de un wheel ya generado, fuera del entorno de análisis:

```bash
python3 -m venv /absolute/path/library-env
/absolute/path/library-env/bin/python -m pip install --no-deps /absolute/path/artifacts/sigma_framework-3.0.0a1-py3-none-any.whl
/absolute/path/library-env/bin/python -I -c 'from sigma import Context, Suite, hash_bytes; print(hash_bytes(b"example", Context.for_suite(Suite.WIDE)).to_bytes().hex())'
```

`reference`, `experiments`, especificaciones, tests, artículo y herramientas se
distribuyen en el archivo separado `sigma-research-3.0.0a1.tar.gz`, generado por
[release_artifacts.py](../scripts/release_artifacts.py). Su
`SOURCE-SHA256.json` identifica cada fuente; el archivo tiene metadatos de tar/gzip
normalizados y una regresión de reproducibilidad binaria. Los datos externos del
piloto no se incorporan automáticamente a ese archivo: requieren custodia aparte
con sus receipts, manifiesto, logs, ledger y hashes originales.

Los comandos de build local disponibles, para una reproducción futura aprobada,
son los siguientes; no publican un release:

```bash
python -m build --no-isolation --outdir /absolute/path/artifacts
python -m scripts.release_artifacts /absolute/path/artifacts --research
```

Producen wheel, sdist de biblioteca, archivo research, `SHA256SUMS` y
`sigma-framework.cdx.json`. El gate verifica el alcance de wheel/sdist, importación
aislada sin `experiments`/`reference` y hash/inspect/verify de las tres suites.
`--require-clean-tag` exige checkout limpio y tag exacto para artefactos publicables;
publicación, PyPI y merge requieren autorización separada. No hay auditoría
criptográfica externa acreditada.

## Entorno y comandos del protocolo

El entorno registrado usa Python 3.13.18, cuatro CPU visibles y las versiones de
[requirements-paper.lock](../requirements-paper.lock). Un entorno de investigación
se prepara desde el archivo research completo o desde el checkout de fuentes:

```bash
python3.13 -m venv /absolute/path/research-env
/absolute/path/research-env/bin/python -m pip install -r requirements-paper.lock
/absolute/path/research-env/bin/python -m pip install --no-deps .
```

Para reproducir el entorno observado debe emplearse el mismo patch de Python.
Los manifiestos de S3 fijan además el ejecutable, paquetes, plataforma, fuentes,
orden, semillas y fase. Un entorno diferente no permite continuar silenciosamente
el manifiesto existente. La investigación se ejecuta desde las fuentes research;
instalar sólo el wheel no instala sus ejecutores.

La secuencia canónica disponible antes de una campaña autorizada es:

```bash
python -m scripts.validate_project --report /absolute/path/engineering.json
python -m experiments.runner check --workspace /absolute/path/data --engineering-report /absolute/path/engineering.json --review docs/paper-internal-review.json
python -m experiments.runner pilot --workspace /absolute/path/data
python -m experiments.runner check --workspace /absolute/path/data
python -m experiments.runner acquire --workspace /absolute/path/data
python -m experiments.runner report --workspace /absolute/path/data
```

No ejecutar ahora `pilot` ni `acquire` sobre el piloto terminal. `report` consume
registros conservados, pero también necesita su fase/manifiesto y presupuesto;
no convierte un piloto parcial en adquisición confirmatoria. El ledger acumula
consumo entre procesos y reanudaciones; un intento fallido no se relanza
automáticamente. Una pérdida de punteros o contabilidad requiere recuperar los
originales, sin escoger semillas nuevas ni sustituir evidencias válidas.

| Recurso | Tope aprobado |
|---|---:|
| CPU por fase, minutos | piloto 20; C 15; T 15; W 120; D 90; A 25; P 160; report 35 |
| CPU acumulada total | 480 minutos |
| Reloj absoluto total | 240 minutos |
| Workers | 4 como máximo, incluidos los backends P8 |
| Evidencia retenida / scratch separado | 2 GiB / 2 GiB |
| Reserva exigida por proyección | 25% por fase y global |

CPU incluye hijos, supervisor, serialización, medición, warmups y análisis. P y
A1/A2 no compiten con otras baterías; la carga de otras aplicaciones del host
impide interpretar tiempos como medidas de una máquina desocupada. El backend
de procesos usa `spawn` y requiere entrypoint protegido con
`if __name__ == '__main__':`; su creación de pools forma parte del coste medido.

## Evidencia del bloqueo y lectura sin adquisición

Workspace retenido: `/tmp/sigma-paper-data`. Manifiesto piloto:
`pilot/912795ac2195bdfcdd89f0b637149798e97a1fd7d7f45072f008b2ad560bfdc0/manifest.json`.
PlanHash canónico:
`097dd358126f2b4c2db5f97b0e4d1773d7eb6783598af3e1abd73c7e718a2e1a`.
El snapshot terminal del ledger registró 1.199,147 s CPU y 721,508 s de reloj:
803,223 s CPU de hijos y 395,924 s del supervisor. Quedaba menos de un segundo
de CPU piloto, dentro del margen de parada de un segundo. El último intento piloto,
`_report-fixture`, conserva estado `cancelled`, señal SIGTERM y motivo
`CPU limit/stop margin for pilot` en el ledger; su log es `pilot-report.log`.
El snapshot está preservado en `/tmp/sigma-paper-terminal-pilot-ledger.json`,
SHA-256 `1731b8f485d2b9f4433322240963fa14e8815c6d9f30e3f69182225a60527f3f`.
El ledger vivo puede contener operaciones posteriores de custodia y diagnóstico
en fase `report`; no reemplazan el resultado terminal del piloto. La
[revisión independiente](paper-pilot-independent-review.md) distingue ambos estados.

La lectura de JSON no inicia el runner ni modifica la contabilidad:

```bash
python3 - <<'PY'
import hashlib, json
from pathlib import Path
raw = Path('/tmp/sigma-paper-terminal-pilot-ledger.json').read_bytes()
assert hashlib.sha256(raw).hexdigest() == '1731b8f485d2b9f4433322240963fa14e8815c6d9f30e3f69182225a60527f3f'
data = json.loads(raw)
pilot = [attempt for attempt in data['attempts'] if attempt['phase'] == 'pilot']
print('CPU piloto, segundos:', data['phase_cpu_ns']['pilot'] / 1e9)
print('Reloj registrado, segundos:', data['elapsed_wall_ns'] / 1e9)
print('Último intento piloto:', pilot[-1]['status'], pilot[-1]['reason'])
PY
```

Optimizar supervisión o reutilizar pools puede reducir trabajo futuro, pero no
devuelve CPU ya consumida ni valida una fuente nueva contra el manifiesto antiguo.
Con el techo piloto exacto de 20 minutos, no hay una continuación válida que
complete ahora el reporting pendiente. S3 y los resultados científicos de S4
permanecen pendientes; el gate de distribución acredita ingeniería de empaquetado.

## Desglose observado y opciones

Los siguientes son costes de ejecución del piloto, incluyendo preparación y
warmups; no son estimaciones confirmatorias del rendimiento criptográfico:

| Componente | CPU acumulada, segundos |
|---|---:|
| Supervisor, diferencia ledger menos CPU cargada a hijos | 395,924 |
| P8, 20 bloques de backends | 251,131 |
| P1, 84 bloques | 146,800 |
| C1–C2, 9 bloques con rutas de conformidad | 124,557 |
| P5, 4 bloques de archivos de 256 MiB | 99,031 |
| Fixture de reporting cancelado | 19,540 |
| Otros bloques | 162,164 |

En el corte `7f4e99e`, la supervisión representó el 33,0% de la CPU registrada.
El código observaba cada 50 ms, recorría `/proc` y el workspace, y reescribía
con `fsync` el ledger completo
en cada transacción; el snapshot terminal ocupa 492.532 bytes. Son mecanismos de
sobrecoste identificables en [resources.py](../experiments/resources.py), pero
no existe un perfil por función que permita atribuir los 395,924 s o prometer
eliminarlos por completo.

En P8, los ocho bloques `process-2`/`process-4` consumieron 239,358 s CPU, el 95,3%
de P8. Los cuatro bloques seriales consumieron 3,781 s y los ocho de threads
7,993 s. En `7f4e99e`, `sigma/backends/branches.py` creaba y cerraba un pool
`spawn` en cada transición: para esas entradas de P8 fueron 552 creaciones de pool
derivadas de sus profundidades registradas, dos warmups y una operación medida.
En ese corte no se había implementado ni medido la reutilización de pools por
evaluación. La rama posterior la implementa y comprueba cancelación, contadores y
paridad; su [revisión](paper-performance-review.md) distingue estas pruebas de
una medición de viabilidad. Estos totales históricos no permiten deducir un
speedup de la versión nueva en un host sin contención.

Las opciones registradas en ese corte eran las siguientes; la ingeniería de la
segunda ya está realizada, con el presupuesto científico todavía pendiente:

1. Conservar el cierre de ingeniería y entregar documentación/artefactos de
   biblioteca con S3 explícitamente bloqueado: no necesita nueva CPU de adquisición.
2. Autorizar sólo optimización de supervisión y vida de pools, seguida de gate y
   revisión de las fuentes nuevas: no autoriza ciencia ni reutilizar el manifiesto
   anterior como si describiera esas fuentes. El ahorro futuro está sin medir y
   los 20 minutos ya consumidos permanecen registrados.
3. Para completar S3, autorizar después una revisión explícita del presupuesto o
   del alcance experimental. El piloto actual no permite fijar una duración
   completa fiable: su reporting quedó sin terminar y no aprobó la proyección.

Ninguna de estas opciones se ejecuta automáticamente, modifica el diseño
silenciosamente o permite reiniciar los contadores.
