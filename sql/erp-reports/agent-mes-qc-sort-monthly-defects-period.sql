-- MES_BATCH_REPORT mes_qc_sort_monthly_defects_period
WITH parameters AS (
    SELECT %s::date AS date_from, %s::date AS date_to, %s::integer AS user_id,
           upper(trim(%s::text)) AS branch, upper(trim(%s::text)) AS material
), scope AS (
    SELECT p.* FROM parameters p JOIN public.userinfo u USING (user_id)
    WHERE p.date_to BETWEEN p.date_from AND p.date_from + 30
      AND (coalesce(u.is_super,0)=1 OR p.branch=ANY(string_to_array(coalesce(u.ds_branchs,''),',')))
)
SELECT s.branch,s.material,to_char(h.date0,'YYYY-MM') AS month,a.ma_loi AS reason,
    sum(a.so_luong_ng) AS ng_quantity
 FROM scope s JOIN public.phtchh h ON h.ma_dvcs=s.branch
 JOIN public.cttchhng a ON a.stt_rec=h.stt_rec AND a.ma_vt=s.material
 WHERE h.ngay_lct BETWEEN s.date_from AND s.date_to
 GROUP BY s.branch,s.material,to_char(h.date0,'YYYY-MM'),a.ma_loi ORDER BY month,reason LIMIT %s
