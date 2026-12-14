-- MES_BATCH_REPORT mes_qc_material_checklist
WITH parameters AS (
 SELECT %s::integer AS user_id, upper(trim(%s::text)) AS branch, upper(trim(%s::text)) AS material
), scope AS (
 SELECT p.* FROM parameters p JOIN public.userinfo u USING (user_id)
 WHERE coalesce(u.is_super,0)=1 OR p.branch=ANY(string_to_array(coalesce(u.ds_branchs,''),','))
)
SELECT s.branch,s.material,d.step_code AS operation,d.ma_nh_chi_tieu AS checklist,
    d.ma_chi_tieu AS criterion,c.ten_chi_tieu AS criterion_name,d.min AS minimum,d.max AS maximum
 FROM scope s JOIN public.qcdmvt a ON a.ma_vt=s.material
 JOIN public.qcdmvtct d ON d.ma_vt=a.ma_vt AND d.step_code=a.step_code AND d.ma_nh_chi_tieu=a.ma_nh_chi_tieu
 JOIN public.qcdmchitieu c ON c.ma_chi_tieu=d.ma_chi_tieu
 WHERE s.branch=ANY(string_to_array(coalesce(c.ds_ma_dvcs,''),','))
 ORDER BY operation,checklist,criterion,d.item LIMIT %s
