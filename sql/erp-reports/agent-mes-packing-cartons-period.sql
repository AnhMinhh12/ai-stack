-- MES_BATCH_REPORT mes_packing_cartons_period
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
    SELECT DISTINCT s.machine, h.id_oi::text AS session_id, h.product_code
    FROM scope s JOIN public.mes_oi_confirm h ON h.machine_code = s.machine
    WHERE h.create_date BETWEEN s.date_from AND s.date_to
)
SELECT f.machine, f.product_code AS product, count(*) AS packing_entries,
       count(DISTINCT nullif(trim(a.serial_tem_thung), '')) AS carton_count, sum(a.quantity) AS packed_quantity
FROM sessions f
JOIN LATERAL (
    SELECT d.serial_tem_thung, d.quantity
    FROM public.mes_oi_dong_thung d
    WHERE d.id_oi = f.session_id AND d.product_code = f.product_code
    OFFSET 0
) a ON true
GROUP BY f.machine, f.product_code ORDER BY product LIMIT %s
