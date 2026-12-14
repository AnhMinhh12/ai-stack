-- MES_BATCH_REPORT mes_mold_change_results_period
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
SELECT s.machine,a.create_date AS day,a.ma_khuon_len AS mold_in,a.ma_khuon_xuong AS mold_out,
    a.kq_len_khuon AS evaluation,
    round((extract(epoch FROM ((a.end_date+a.end_time)-(a.create_date+a.create_time)))/60)::numeric,2) AS change_minutes
 FROM scope s JOIN public.mes_oi_van_hanh_khuon a ON a.machine_code=s.machine
 WHERE a.create_date BETWEEN s.date_from AND s.date_to
   AND EXISTS(SELECT 1 FROM public.new_oi_cbsx c WHERE c.id_cbsx=a.id_cbsx)
 ORDER BY day DESC,a.create_time DESC,a.id_vh LIMIT %s
