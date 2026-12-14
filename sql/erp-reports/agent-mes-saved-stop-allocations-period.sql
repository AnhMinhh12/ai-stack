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
SELECT s.machine, a.ma_loi AS reason_code, count(*) AS allocation_count,
       round(sum(a.thoi_gian_dung)::numeric, 2) AS allocated_minutes
FROM scope s
JOIN public.mes_oi_allocation_stop_line a ON a.line_code = s.machine
 AND a.start_date BETWEEN s.date_from AND s.date_to
GROUP BY s.machine, a.ma_loi
ORDER BY allocated_minutes DESC NULLS LAST, a.ma_loi LIMIT %s
