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
), setup AS (
    SELECT a.id_setup, a.machine_code,
           round((extract(epoch FROM ((a.end_date + a.end_time) - (a.create_date + a.create_time))) / 60)::numeric, 2) AS minutes
    FROM public.mes_oi_setup_may a JOIN scope s ON s.machine = a.machine_code
    WHERE a.create_date BETWEEN s.date_from AND s.date_to
      AND a.end_date >= a.create_date AND a.end_time IS NOT NULL
), incident AS (
    SELECT p.id_setup,
           round(sum(extract(epoch FROM (p.end_time - p.create_time)) / 60)::numeric, 2) AS minutes
    FROM public.mes_oi_setup_may_pause p JOIN setup a USING (id_setup)
    WHERE p.end_time > p.create_time
    GROUP BY p.id_setup
)
SELECT a.machine_code AS machine, count(*) AS setup_count, sum(a.minutes) AS setup_minutes,
       sum(i.minutes) AS incident_minutes
FROM setup a LEFT JOIN incident i USING (id_setup)
GROUP BY a.machine_code LIMIT %s
