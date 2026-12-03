-- GOLD: los mismos marts que analytics/lake_pipeline.py arma en Redshift, ahora como materialized views.
-- Una materialized view se refresca sola cuando corre el pipeline (y si puede, solo con lo que cambió).
-- ${catalog} lo reemplaza el pipeline con su configuración (resources/pipeline.yml).

CREATE OR REFRESH MATERIALIZED VIEW ${catalog}.gold.transferencias_diarias
COMMENT 'Transferencias por día (hora argentina), rail y estado, con p95 de acreditación'
AS SELECT to_date(from_utc_timestamp(created_at, 'America/Argentina/Buenos_Aires')) AS fecha, rail, status,
          count(*) AS cantidad, sum(amount) AS monto,
          percentile_cont(0.95) WITHIN GROUP (ORDER BY timestampdiff(MILLISECOND, created_at, credited_at) / 1000.0)
            AS p95_seg_acreditacion
   FROM ${catalog}.silver.transfers
   GROUP BY 1, 2, 3;

CREATE OR REFRESH MATERIALIZED VIEW ${catalog}.gold.prepaga_por_empresa
COMMENT 'Tarjetas, activación y saldo sin usar por empresa'
AS WITH saldos AS (  -- primero por tarjeta: si no, el JOIN con movimientos repite cada tarjeta N veces
     SELECT card_id, sum(CASE type WHEN 'CARGA' THEN amount ELSE -amount END) AS saldo
     FROM ${catalog}.silver.card_movements GROUP BY card_id
   )
   SELECT e.company_id, e.segment, count(*) AS tarjetas,
          avg(CASE WHEN t.status = 'ACTIVA' THEN 1.0 ELSE 0 END) AS tasa_activacion,
          coalesce(sum(s.saldo), 0) AS saldo_ocioso
   FROM ${catalog}.silver.companies e
   JOIN ${catalog}.silver.cards t USING (company_id)
   LEFT JOIN saldos s USING (card_id)
   GROUP BY 1, 2;
