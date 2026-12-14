-- MES_BATCH_REPORT mes_ng_session_detail_period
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
 SELECT DISTINCT s.machine,h.id_oi,h.product_code,h.mes_scheduling_code
 FROM scope s JOIN public.mes_oi_confirm h ON h.machine_code=s.machine
 WHERE h.create_date BETWEEN s.date_from AND s.date_to AND h.end_date<=s.date_to
 )
 SELECT h.machine,h.id_oi AS session_id,h.mes_scheduling_code AS work_order,h.product_code AS product,
    count(*) AS registrations,sum(a.ng_qty) AS ng_quantity
 FROM sessions h JOIN public.mes_oi_ng_confirm a USING(id_oi,product_code)
 GROUP BY h.machine,h.id_oi,h.mes_scheduling_code,h.product_code
 ORDER BY work_order,session_id,product LIMIT %s
