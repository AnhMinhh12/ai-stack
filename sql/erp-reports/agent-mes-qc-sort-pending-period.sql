-- MES_BATCH_REPORT mes_qc_sort_pending_period
WITH parameters AS (
    SELECT %s::date AS date_from, %s::date AS date_to, %s::integer AS user_id,
           upper(trim(%s::text)) AS branch, upper(trim(%s::text)) AS material
), scope AS (
    SELECT p.* FROM parameters p JOIN public.userinfo u USING (user_id)
    WHERE p.date_to BETWEEN p.date_from AND p.date_from + 30
      AND (coalesce(u.is_super,0)=1 OR p.branch=ANY(string_to_array(coalesce(u.ds_branchs,''),',')))
), requested AS (
 SELECT s.branch,s.material,h.stt_rec,h.so_ct,sum(d.so_luong) AS requested_quantity
 FROM scope s JOIN public.phtchh h ON h.ma_dvcs=s.branch
 JOIN public.cttchh d ON d.stt_rec=h.stt_rec AND d.ma_vt=s.material
 WHERE d.ngay_ct BETWEEN s.date_from AND s.date_to
 GROUP BY s.branch,s.material,h.stt_rec,h.so_ct
 ), amounts AS (
 SELECT r.*,
    requested_quantity-coalesce((SELECT sum(o.so_luong) FROM public.cttchhok o WHERE o.stt_rec=r.stt_rec AND o.ma_vt=r.material),0)
    -coalesce((SELECT sum(n.so_luong) FROM public.cttchhng n WHERE n.stt_rec=r.stt_rec AND n.ma_vt=r.material),0) AS pending_quantity
 FROM requested r
 )
 SELECT branch,material,so_ct AS document,requested_quantity,pending_quantity FROM amounts
 WHERE pending_quantity>0 ORDER BY document LIMIT %s
