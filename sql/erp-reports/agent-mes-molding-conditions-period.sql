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
SELECT s.machine, h.id_setup AS setup_id, h.ma_sp AS material, h.ma_khuon AS mold,
       h.create_date AS setup_day, d.type_dk AS condition_type,
       nullif(trim(d.phun_va_nen ->> 'al_max'), '')::numeric AS max_pressure,
       nullif(trim(d.phun_va_nen ->> 'time_cool'), '')::numeric AS cooling_time
FROM scope s
JOIN public.mes_oi_setup_may h ON h.machine_code = s.machine AND h.create_date BETWEEN s.date_from AND s.date_to
JOIN public.mes_oi_setup_may_ct d ON d.id_setup = h.id_setup
ORDER BY h.create_date DESC, h.create_time DESC, h.id_setup, d.type_dk, d.create_date, d.create_time
LIMIT %s
