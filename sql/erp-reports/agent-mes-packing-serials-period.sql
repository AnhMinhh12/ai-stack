-- MES_BATCH_REPORT mes_packing_serials_period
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
), cartons AS (
    SELECT DISTINCT f.machine, f.date_from, f.date_to, d.serial_tem_thung
    FROM sessions f
    JOIN LATERAL (
        SELECT dt.serial_tem_thung
        FROM public.mes_oi_dong_thung dt
        WHERE dt.id_oi = f.session_id
          AND nullif(trim(dt.serial_tem_thung), '') IS NOT NULL
        OFFSET 0
    ) d ON true
)
SELECT c.machine,
       e.ma_sp AS product,
       e.date0 AS packing_date,
       count(DISTINCT e.serial_tem_thung) AS carton_count,
       count(*) AS product_serial_count,
       sum(e.so_luong) AS packed_quantity
FROM cartons c
JOIN LATERAL (
    SELECT ee.serial_tem_thung, ee.ma_sp, ee.so_luong, ee.date0
    FROM public.mes_oi_dong_thung_eero ee
    WHERE ee.serial_tem_thung = c.serial_tem_thung
      AND ee.date0 BETWEEN c.date_from AND c.date_to
    OFFSET 0
) e ON true
GROUP BY c.machine, e.ma_sp, e.date0
ORDER BY packing_date, product
LIMIT %s
