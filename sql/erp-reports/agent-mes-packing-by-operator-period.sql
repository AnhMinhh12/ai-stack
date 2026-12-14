-- MES_BATCH_REPORT mes_packing_by_operator_period
WITH parameters AS (
    SELECT %s::date AS date_from, %s::date AS date_to, %s::integer AS user_id,
           upper(trim(%s::text)) AS machine
), scope AS (
    SELECT p.*
    FROM parameters p JOIN public.userinfo u USING (user_id)
    WHERE p.date_to BETWEEN p.date_from AND p.date_from + 30
      AND EXISTS (
          SELECT 1 FROM public.mflist_line l
          WHERE l.line_code = p.machine
            AND (coalesce(u.is_super, 0) = 1
                 OR l.branch_code = ANY(string_to_array(coalesce(u.ds_branchs, ''), ',')))
      )
), sessions AS (
    SELECT DISTINCT s.machine, s.date_from, s.date_to, h.id_oi::text AS session_id
    FROM scope s JOIN public.mes_oi_confirm h ON h.machine_code = s.machine
    WHERE h.create_date BETWEEN s.date_from - 7 AND s.date_to
), packed AS (
    SELECT f.machine, d.id_oi, d.serial_tem_thung, d.product_code, d.stt, d.quantity,
           (d.create_date + d.create_time) AS pack_ts
    FROM sessions f
    JOIN LATERAL (
        SELECT dt.id_oi, dt.serial_tem_thung, dt.product_code, dt.stt, dt.quantity,
               dt.create_date, dt.create_time
        FROM public.mes_oi_dong_thung dt
        WHERE dt.id_oi = f.session_id
          AND dt.create_date BETWEEN f.date_from AND f.date_to
        OFFSET 0
    ) d ON true
), attributed AS (
    SELECT DISTINCT p.machine, p.id_oi, p.serial_tem_thung, p.product_code, p.stt, p.quantity,
           b.staff_code
    FROM packed p
    JOIN public.mes_oi_nv_dung_may b ON b.id_oi = p.id_oi
    WHERE nullif(trim(b.staff_code), '') IS NOT NULL
      AND (
          (b.date_kt IS NOT NULL AND b.date_kt > DATE '1900-01-01'
           AND p.pack_ts BETWEEN (b.date0 + b.time0) AND (b.date_kt + b.time_kt))
          OR
          ((b.date_kt IS NULL OR b.date_kt <= DATE '1900-01-01')
           AND p.pack_ts > (b.date0 + b.time0))
      )
), overlap_counts AS (
    SELECT id_oi, serial_tem_thung, stt, count(*) AS operator_count
    FROM attributed
    GROUP BY id_oi, serial_tem_thung, stt
)
SELECT a.machine,
       a.staff_code AS operator_code,
       a.product_code AS product,
       count(*) AS packing_entries,
       count(DISTINCT nullif(trim(a.serial_tem_thung), '')) AS carton_count,
       count(DISTINCT nullif(trim(a.serial_tem_thung), '')) FILTER (WHERE o.operator_count > 1) AS shared_carton_count,
       sum(a.quantity) AS packed_quantity
FROM attributed a
JOIN overlap_counts o USING (id_oi, serial_tem_thung, stt)
GROUP BY a.machine, a.staff_code, a.product_code
ORDER BY operator_code, product
LIMIT %s
