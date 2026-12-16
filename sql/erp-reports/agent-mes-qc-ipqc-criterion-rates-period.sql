-- MES_BATCH_REPORT mes_qc_ipqc_criterion_rates_period
WITH parameters AS (
    SELECT %s::date AS date_from, %s::date AS date_to, %s::integer AS user_id,
           upper(trim(%s::text)) AS branch, upper(trim(%s::text)) AS material
), scope AS (
    SELECT p.* FROM parameters p JOIN public.userinfo u USING (user_id)
    WHERE p.date_to BETWEEN p.date_from AND p.date_from + 30
      AND (coalesce(u.is_super,0)=1 OR p.branch=ANY(string_to_array(coalesce(u.ds_branchs,''),',')))
)
SELECT s.branch,h.ma_sp AS material,h.ma_cong_doan AS operation,d.ma_chi_tieu AS criterion,count(*) AS entries,
    count(*) FILTER (WHERE d.ket_qua='3') AS failed_entries,
    round(100.0*count(*) FILTER (WHERE d.ket_qua='3')/count(*),4) AS failure_pct
 FROM scope s JOIN public.phpqc h ON h.ma_dvcs=s.branch AND (s.material='' OR h.ma_sp=s.material)
 JOIN public.ctpqc d ON d.stt_rec=h.stt_rec
 WHERE h.ngay_ct BETWEEN s.date_from AND s.date_to
 GROUP BY s.branch,h.ma_sp,h.ma_cong_doan,d.ma_chi_tieu ORDER BY material,operation,criterion LIMIT %s
