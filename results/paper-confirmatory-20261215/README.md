# Campaña confirmatoria terminada y revisión de conclusiones

Instantánea preparada el 16 de diciembre de 2026 para subir a GitHub por petición
del usuario. Contiene el informe completo de la campaña, las siete figuras en sus
formatos originales, las tres tablas, los manifiestos y la evidencia de revisión.
No vuelve a ejecutar experimentos ni altera los archivos científicos sellados.

- [Conclusiones revisadas](../../docs/paper-conclusions-review.md).
- [Contrastes primarios](report/primary-tests.json) y [cobertura](report/coverage.json).
- [Informe del runner](report/runner-report.json), [procedencia](report/provenance.json)
  e [índice original de evidencia](report/evidence-index.json).
- [Auditoría estadística independiente](review/statistics-independent.json)
  y [auditoría de integridad independiente](review/evidence-independent.json).
- [Manifiesto confirmatorio](manifests/confirmatory.json),
  [manifiesto piloto](manifests/pilot.json) y [calibración](execution/calibration.json).
- [Ledger acumulado](execution/resource-ledger.json),
  [política temporal autorizada](execution/unlimited-execution-policy.json)
  y [estado final](execution/progress.json).
- [Índice SHA-256 de esta instantánea](INDEX.json).

El confirmatorio contiene **4153 bloques válidos**, incluidos cuatro censurados
de A2. Los nueve contrastes primarios se reproducen con sus límites declarados.
El artículo y S4 siguen pendientes; la subida a GitHub no cambia ese estado ni
certifica seguridad criptográfica de producción. Los topes temporales originales
fueron sustituidos expresamente por ejecución sin límites de CPU y reloj.

Las observaciones corresponden al commit científico
`8736a6face6b9d7b00d76b27c964364332cbd4af`, con hash de fuentes
`0e8e3e7af7a6799502d07beaf79b7bc8269b1af35ddfd3b1dec3f9566bf54b53`.
La revisión documental está en `4b6dc1b15c6c50ab41b9805db600affec4fd2d93`.
Los documentos sellados conservan sus rutas absolutas y su estado de publicación
en el momento de creación; se copian byte a byte para mantener sus hashes.

Los arrays, registros originales por bloque, recibos y logs de adquisición siguen
en las dos custodias físicas externas que identifica la revisión. Su almacenamiento
fuera de Git sigue el contrato de [resultados y custodia](../../docs/SIGMA-PAPER-PLAN.md).
Esta instantánea publica sus identidades, resúmenes y resultados de artículo; no
convierte los datos históricos o del piloto en observaciones confirmatorias nuevas.

`review/audit_evidence.py` es la consolidación no reejecutada de tres etapas de
auditoría; los dos intentos preliminares y sus predicados corregidos se conservan.
La regeneración representativa de F3 sí coincidió byte a byte en SVG, PDF y PNG.
Para los contratos del análisis, véase [REPORTING.md](../../experiments/REPORTING.md).
