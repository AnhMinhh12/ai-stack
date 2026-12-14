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
), events AS (
    SELECT b.error_code, b.end_date, b.end_time, b.create_date, b.create_time
    FROM public.mes_oi_stop_line b CROSS JOIN scope s
    WHERE EXISTS (
        SELECT 1 FROM public.mes_oi_confirm a
        WHERE a.id_oi = b.id_oi AND a.machine_code = s.machine AND a.sp_chinh_yn = 1
          AND a.create_date BETWEEN s.date_from AND s.date_to
    )
)
SELECT s.machine, e.error_code AS reason_code, count(*) AS event_count,
       round(sum(coalesce(extract(epoch FROM (
           (e.end_date + e.end_time) - (e.create_date + e.create_time)
       )) / 60, 0))::numeric, 2) AS stop_minutes
FROM scope s CROSS JOIN events e
GROUP BY s.machine, e.error_code ORDER BY stop_minutes DESC, e.error_code LIMIT %s
