-- MES_BATCH_REPORT mes_qc_defect_details_period
WITH parameters AS (
    SELECT %s::date AS date_from, %s::date AS date_to, %s::integer AS user_id,
           upper(trim(%s::text)) AS branch, upper(trim(%s::text)) AS material
), scope AS (
    SELECT p.* FROM parameters p JOIN public.userinfo u USING (user_id)
    WHERE p.date_to BETWEEN p.date_from AND p.date_from + 30
      AND (coalesce(u.is_super,0)=1 OR p.branch=ANY(string_to_array(coalesce(u.ds_branchs,''),',')))
), defects AS (
 SELECT s.branch,s.material,'IQC' AS inspection,h.so_ct AS document,h.ngay_ct AS day,
    a.ma_chi_tieu AS criterion,a.ma_loi AS defect,a.so_luong_loi AS defect_quantity
 FROM scope s JOIN public.phiqc h ON h.ma_dvcs=s.branch AND h.ma_vt=s.material
 JOIN public.ctiqcloi a ON a.stt_rec=h.stt_rec
 WHERE h.ngay_ct BETWEEN s.date_from AND s.date_to
 UNION ALL
 SELECT s.branch,s.material,'IPQC',h.so_ct,h.ngay_ct,a.ma_chi_tieu,a.ma_loi,a.so_luong_loi
 FROM scope s JOIN public.phpqc h ON h.ma_dvcs=s.branch AND h.ma_sp=s.material
 JOIN public.ctpqcloi a ON a.stt_rec=h.stt_rec
 WHERE h.ngay_ct BETWEEN s.date_from AND s.date_to
 )
 SELECT * FROM defects ORDER BY day DESC,inspection,document,criterion,defect,defect_quantity LIMIT %s
