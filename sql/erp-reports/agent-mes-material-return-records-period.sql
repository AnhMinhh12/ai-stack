-- MES_BATCH_REPORT mes_material_return_records_period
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
SELECT s.machine,a.date0 AS day,a.id_oi AS session_id,a.ma_vt AS material,nullif(trim(a.dvt),'') AS unit,
            a.sl_can_thu_hoi AS planned_return,a.sl_sau_can AS weighed_quantity
     FROM scope s CROSS JOIN public.mes_oi_material_history a
     WHERE a.id_oi <> '' AND a.date0 BETWEEN s.date_from AND s.date_to
       AND (EXISTS (SELECT 1 FROM public.mes_oi_confirm h WHERE h.id_oi=a.id_oi AND h.machine_code=s.machine)
         OR (NOT EXISTS (SELECT 1 FROM public.mes_oi_confirm h WHERE h.id_oi=a.id_oi)
             AND EXISTS (SELECT 1 FROM public.new_oi_cbsx c WHERE c.id_cbsx=a.id_oi AND c.line_code=s.machine)))
     ORDER BY day DESC,a.time0 DESC,a.id_oi,a.ma_vt,a.stt LIMIT %s
