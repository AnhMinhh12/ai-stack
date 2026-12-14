-- MES_BATCH_REPORT mes_qc_inspection_headers_period
WITH parameters AS (
    SELECT %s::date AS date_from, %s::date AS date_to, %s::integer AS user_id,
           upper(trim(%s::text)) AS branch, upper(trim(%s::text)) AS material
), scope AS (
    SELECT p.* FROM parameters p JOIN public.userinfo u USING (user_id)
    WHERE p.date_to BETWEEN p.date_from AND p.date_from + 30
      AND (coalesce(u.is_super,0)=1 OR p.branch=ANY(string_to_array(coalesce(u.ds_branchs,''),',')))
), headers AS (
 SELECT s.branch,s.material,'IQC' AS inspection,h.so_ct AS document,h.ngay_ct AS day,
    h.ket_qua AS inspection_result,h.so_luong_mau AS sample_quantity,h.so_luong_ok AS ok_quantity,h.so_luong_ng AS ng_quantity
 FROM scope s JOIN public.phiqc h ON h.ma_dvcs=s.branch AND h.ma_vt=s.material
 WHERE h.ngay_ct BETWEEN s.date_from AND s.date_to
 UNION ALL
 SELECT s.branch,s.material,'IPQC',h.so_ct,h.ngay_ct,h.ket_qua,h.so_luong_mau,h.so_luong_ok,h.so_luong_ng
 FROM scope s JOIN public.phpqc h ON h.ma_dvcs=s.branch AND h.ma_sp=s.material
 WHERE h.ngay_ct BETWEEN s.date_from AND s.date_to
 )
 SELECT * FROM headers ORDER BY day DESC,inspection,document LIMIT %s
