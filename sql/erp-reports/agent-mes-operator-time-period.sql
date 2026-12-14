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
), entries AS (
    SELECT a.id_oi, extract(epoch FROM (
             (a.date_kt + a.time_kt::time) - (a.date0 + a.time0::time)
           )) / 60 AS person_minutes
    FROM public.mes_oi_nv_dung_may a CROSS JOIN scope s
    WHERE a.date0 BETWEEN s.date_from AND s.date_to
      AND EXISTS (
          SELECT 1 FROM public.mes_oi_confirm h
          WHERE h.id_oi = a.id_oi AND h.product_code = a.ma_sp AND h.machine_code = s.machine
      )
)
SELECT s.machine, count(DISTINCT e.id_oi) AS session_count, count(*) AS operator_entry_count,
       round(sum(e.person_minutes)::numeric, 2) AS person_minutes
FROM scope s CROSS JOIN entries e
GROUP BY s.machine LIMIT %s
