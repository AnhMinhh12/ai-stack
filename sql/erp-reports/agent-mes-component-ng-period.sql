-- MES_BATCH_REPORT mes_component_ng_period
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
)
SELECT s.machine,a.material_code AS material,a.error_code AS reason,a.phan_loai AS category,
            sum(a.ng_qty) AS ng_quantity
     FROM scope s CROSS JOIN public.mes_oi_ng_materrial a
     WHERE EXISTS (SELECT 1 FROM public.mes_oi_confirm h WHERE h.id_oi=a.id_oi AND h.machine_code=s.machine
       AND h.create_date BETWEEN s.date_from AND s.date_to AND h.end_date<=s.date_to)
     GROUP BY s.machine,a.material_code,a.error_code,a.phan_loai
     ORDER BY material,reason,category LIMIT %s
