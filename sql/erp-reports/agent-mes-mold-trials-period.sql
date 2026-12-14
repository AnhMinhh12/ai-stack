-- MES_BATCH_REPORT mes_mold_trials_period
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
SELECT s.machine,a.create_date AS day,a.id_oi AS session_id,a.mes_scheduling_code AS work_order,
    a.product_code AS product,k.mold_code AS mold
 FROM scope s JOIN public.mes_oi_confirm a ON a.machine_code=s.machine
 JOIN LATERAL (SELECT DISTINCT b.mold_code FROM public.mes_scheduling_output b
    WHERE b.mes_scheduling_code=a.mes_scheduling_code AND b.product_code=a.product_code
 ) k ON true
 WHERE a.create_date BETWEEN s.date_from AND s.date_to
   AND EXISTS(SELECT 1 FROM public.phlsx h WHERE h.so_ct=a.production_order AND h.ma_gd=3)
 ORDER BY day DESC,a.create_time DESC,a.id_oi,a.product_code,k.mold_code LIMIT %s
