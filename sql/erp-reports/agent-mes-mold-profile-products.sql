-- MES_BATCH_REPORT mes_mold_profile_products
WITH parameters AS (
 SELECT %s::integer AS user_id, upper(trim(%s::text)) AS branch, upper(trim(%s::text)) AS mold
), scope AS (
 SELECT p.* FROM parameters p JOIN public.userinfo u USING (user_id)
 WHERE coalesce(u.is_super,0)=1 OR p.branch=ANY(string_to_array(coalesce(u.ds_branchs,''),','))
)
SELECT s.branch,s.mold,d.ma_sp AS product,d.cavity,d.chu_ki AS cycle,h.status AS profile_status
 FROM scope s JOIN public.dmhosokhuon h ON h.ma_khuon=s.mold AND h.branch_code=s.branch
 JOIN public.dmhosokhuonsp d ON d.ma_khuon=h.ma_khuon
 ORDER BY product,d.ln LIMIT %s
