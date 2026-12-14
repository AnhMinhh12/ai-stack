-- MES_BATCH_REPORT mes_stop_reason_summary_period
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
SELECT s.machine,a.error_code AS reason,
    (SELECT max(d.ten_loi) FROM public.dmnndungmay d WHERE d.ma_loi=a.error_code) AS reason_name,
    count(*) AS event_count,
    round(sum(CASE WHEN a.end_date>=a.create_date
        THEN extract(epoch FROM ((a.end_date+a.end_time)-(a.create_date+a.create_time)))/60 END)::numeric,2) AS stop_minutes
 FROM scope s JOIN public.mes_oi_stop_line a ON a.machine_code=s.machine
 WHERE a.create_date BETWEEN s.date_from AND s.date_to
   AND EXISTS(SELECT 1 FROM public.mes_oi_confirm h WHERE h.id_oi=a.id_oi AND h.machine_code=s.machine)
 GROUP BY s.machine,a.error_code ORDER BY stop_minutes DESC NULLS LAST,reason LIMIT %s
