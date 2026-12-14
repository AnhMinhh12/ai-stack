-- MES_BATCH_REPORT mes_work_order_register_period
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
SELECT s.machine,a.start_date AS day,a.mes_scheduling_code AS work_order,a.product_code AS product,
            a.production_order,a.uom AS unit,a.quantity AS planned_quantity,a.status_wo AS status_code
     FROM scope s JOIN public.mes_scheduling_output a ON a.machine_code=s.machine
     WHERE a.start_date BETWEEN s.date_from AND s.date_to
     ORDER BY day DESC,a.start_time DESC,a.mes_scheduling_code,a.ln LIMIT %s
