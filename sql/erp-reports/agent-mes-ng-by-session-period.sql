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
    SELECT DISTINCT a.id_oi, a.product_code, a.mes_scheduling_code
    FROM public.mes_oi_confirm a JOIN scope s ON s.machine = a.machine_code
    WHERE a.create_date BETWEEN s.date_from AND s.date_to
      AND a.end_date <= s.date_to
), detail AS (
    SELECT h.id_oi, h.product_code, h.mes_scheduling_code, n.ng_qty
    FROM sessions h JOIN public.mes_oi_ng_confirm n USING (id_oi, product_code)
)
SELECT s.machine, count(DISTINCT (d.id_oi, d.product_code, d.mes_scheduling_code)) AS session_groups_with_ng,
       count(*) AS registration_count, sum(d.ng_qty) AS ng_quantity
FROM scope s CROSS JOIN detail d
GROUP BY s.machine LIMIT %s
