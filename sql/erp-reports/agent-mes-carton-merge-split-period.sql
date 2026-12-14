-- MES_BATCH_REPORT mes_carton_merge_split_period
WITH parameters AS (
    SELECT %s::date AS date_from, %s::date AS date_to, %s::integer AS user_id,
           upper(trim(%s::text)) AS branch, upper(trim(%s::text)) AS material
), scope AS (
    SELECT p.*
    FROM parameters p JOIN public.userinfo u USING (user_id)
    WHERE p.date_to BETWEEN p.date_from AND p.date_from + 30
      AND (coalesce(u.is_super, 0) = 1
           OR p.branch = ANY(string_to_array(coalesce(u.ds_branchs, ''), ',')))
), matched_logs AS (
    SELECT s.branch, s.material, l.date0 AS event_date, l.id_carton, l.id_carton_new
    FROM scope s
    JOIN public.intem_carton_log l
      ON l.date0 BETWEEN s.date_from AND s.date_to
    WHERE EXISTS (
        SELECT 1
        FROM public.mes_oi_dong_thung d
        JOIN public.phlsx p ON p.so_ct = d.production_order
        WHERE d.serial_tem_thung = l.id_carton
          AND d.product_code = s.material
          AND p.ma_dvcs = s.branch
    )
)
SELECT m.branch,
       m.material,
       m.event_date,
       count(*) AS link_count,
       count(DISTINCT m.id_carton) AS source_carton_count,
       count(DISTINCT m.id_carton_new) AS target_carton_count
FROM matched_logs m
GROUP BY m.branch, m.material, m.event_date
ORDER BY m.event_date
LIMIT %s
