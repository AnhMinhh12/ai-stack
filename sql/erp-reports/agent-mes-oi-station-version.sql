WITH parameters AS (
    SELECT %s::integer AS user_id, upper(trim(%s::text)) AS machine
), scope AS (
    SELECT p.machine FROM parameters p JOIN public.userinfo u USING (user_id)
    WHERE EXISTS (
        SELECT 1 FROM public.mflist_line l
        WHERE l.line_code = p.machine AND l.status = '1'
          AND (coalesce(u.is_super, 0) = 1
               OR l.branch_code = ANY(string_to_array(coalesce(u.ds_branchs, ''), ',')))
    )
)
SELECT s.machine, a.station_code AS station, v.version, v.date2 AS updated_day
FROM scope s JOIN public.mflist_line_station a ON a.line_code = s.machine
LEFT JOIN public.mes_oi_version v ON v.ip = a.ip
WHERE a.ip <> ''
ORDER BY a.number_order, a.station_code, v.date2 DESC NULLS LAST, v.time2 DESC NULLS LAST, v.version
LIMIT %s
