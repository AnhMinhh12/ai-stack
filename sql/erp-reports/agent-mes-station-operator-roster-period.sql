-- MES_BATCH_REPORT mes_station_operator_roster_period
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
SELECT s.machine,a.date0 AS day,a.staff_code AS employee_code,
            count(DISTINCT a.id_oi) AS session_count,count(a.staff_code) AS assignment_count
     FROM scope s CROSS JOIN public.mes_oi_nv_dung_may a
     WHERE a.date0 BETWEEN s.date_from AND s.date_to AND a.mes_scheduling_code<>'' AND a.staff_code<>''
       AND EXISTS (SELECT 1 FROM public.mes_oi_confirm h WHERE h.id_oi=a.id_oi AND h.machine_code=s.machine)
     GROUP BY s.machine,a.date0,a.staff_code ORDER BY day DESC,employee_code LIMIT %s
