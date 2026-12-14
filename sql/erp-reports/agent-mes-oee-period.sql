-- MESBCOEE, one explicitly selected line and an inclusive reporting period.
WITH opt AS (
 SELECT max(CASE WHEN option_name='SHIFT_END_TIME' THEN value1 END)::time AS shift,
 max(CASE WHEN option_name='THOI_GIAN_MO_RONG_OI' THEN value1 END)::int AS padding,
 max(CASE WHEN option_name='MA_LOI_OEE' THEN value1 END) AS codes
 FROM public.sys_options WHERE option_name IN ('SHIFT_END_TIME','THOI_GIAN_MO_RONG_OI','MA_LOI_OEE')
), period AS (
 SELECT %s::date+shift lo, (%s::date+1)+shift hi, codes, coalesce(padding,0)*interval '1 minute' pad FROM opt
), selected AS (
 SELECT DISTINCT l.line_code AS machine
 FROM public.mflist_line l
 JOIN public.userinfo u ON u.user_id = %s
 WHERE l.line_code = upper(trim(%s::text))
   AND (coalesce(u.is_super,0) = 1
        OR l.branch_code = ANY(string_to_array(coalesce(u.ds_branchs,''),',')))
),
timeline AS (
 SELECT a.id_oi,a.machine_code,a.product_code,a.mes_scheduling_code,a.cycle_plan,
 extract(epoch FROM ((a.end_date+a.end_time)-(a.create_date+a.create_time)))/60 working
 FROM public.mes_oi_confirm a JOIN selected s ON s.machine=a.machine_code CROSS JOIN period p
 WHERE a.sp_chinh_yn=1 AND a.end_date NOT IN ('1900-01-01','0001-01-01')
 AND a.create_date+a.create_time BETWEEN p.lo-p.pad AND p.hi+p.pad
 AND a.end_date+a.end_time<=p.hi+p.pad
 AND EXISTS (SELECT 1 FROM public.mflist_line l WHERE l.line_code=a.machine_code)
), ok AS (
 SELECT x.id_oi,x.product_code,sum(x.quantity) qty
 FROM public.mes_oi_dong_thung x JOIN timeline t ON t.id_oi=x.id_oi CROSS JOIN period p
 WHERE x.create_date+x.create_time BETWEEN p.lo AND p.hi GROUP BY x.id_oi,x.product_code
), ng AS (
 SELECT x.id_oi,x.product_code,sum(x.ng_qty) qty
 FROM public.mes_oi_ng_confirm x JOIN timeline t ON t.id_oi=x.id_oi CROSS JOIN period p
 WHERE x.create_date+x.create_time BETWEEN p.lo AND p.hi GROUP BY x.id_oi,x.product_code
), shots AS (
 SELECT x.id_oi,sum(x.quantity_product) qty
 FROM public.mes_oi_bo_shot x JOIN timeline t ON t.id_oi=x.id_oi CROSS JOIN period p
 WHERE x.date0+x.time0 BETWEEN p.lo AND p.hi GROUP BY x.id_oi
), grouped_oi AS (
 SELECT t.id_oi,max(t.machine_code) machine,max(t.working) working,max(t.cycle_plan) cycle_plan,
 max(t.product_code) product,max(m.mold_code) mold,
 max(m.mold_variants) AS mold_variants,
 sum(coalesce(o.qty,0)) ok_qty,sum(coalesce(n.qty,0)) ng_qty,max(coalesce(b.qty,0)) shot_qty
 FROM timeline t
 LEFT JOIN LATERAL (SELECT min(mold_code) mold_code, count(DISTINCT mold_code) AS mold_variants FROM public.mes_scheduling_output WHERE mes_scheduling_code=t.mes_scheduling_code) m ON true
 LEFT JOIN ok o ON o.id_oi=t.id_oi AND o.product_code=t.product_code
 LEFT JOIN ng n ON n.id_oi=t.id_oi AND n.product_code=t.product_code
 LEFT JOIN shots b ON b.id_oi=t.id_oi GROUP BY t.id_oi
), by_machine AS (
 SELECT g.machine,sum(g.working) working,sum(g.ok_qty) ok_count,
 sum(coalesce(g.ok_qty*g.cycle_plan/nullif(k.cavity,0)/60,0)) ok_min,
 sum(coalesce(g.ng_qty*g.cycle_plan/nullif(k.cavity,0)/60,0)) ng_min,
 sum(coalesce(g.shot_qty*g.cycle_plan/nullif(k.cavity,0)/60,0)) shot_min
 FROM grouped_oi g LEFT JOIN LATERAL (
 SELECT min(cavity) cavity, count(DISTINCT cavity) AS cavity_variants FROM public.dmhosokhuonsp WHERE ma_khuon=g.mold AND ma_sp=g.product
 ) k ON true GROUP BY g.machine
 HAVING max(g.mold_variants) <= 1 AND max(k.cavity_variants) <= 1
), stops AS (
 SELECT x.machine_code machine,
 sum(extract(epoch FROM ((x.end_date+x.end_time)-(x.create_date+x.create_time)))/60) all_min,
 sum(CASE WHEN p.codes='' OR x.error_code=ANY(string_to_array(p.codes,',')) THEN
 extract(epoch FROM ((x.end_date+x.end_time)-(x.create_date+x.create_time)))/60 ELSE 0 END) filtered_min
 FROM public.mes_oi_stop_line x JOIN selected s ON s.machine=x.machine_code CROSS JOIN period p
 WHERE x.create_date+x.create_time BETWEEN p.lo-p.pad AND p.hi+p.pad AND x.end_date+x.end_time<=p.hi+p.pad
 GROUP BY x.machine_code
), allocated AS (
 SELECT x.line_code machine,
 sum(CASE WHEN x.end_date+x.end_time>=p.lo AND x.start_date+x.start_time<=p.hi THEN
 extract(epoch FROM (least(x.end_date+x.end_time,p.hi)-greatest(x.start_date+x.start_time,p.lo)))/60 ELSE 0 END) load_reduction
 FROM public.mes_oi_allocation_stop_line x JOIN selected s ON s.machine=x.line_code CROSS JOIN period p
 WHERE x.start_date+x.start_time>p.lo AND (p.codes='' OR x.ma_loi=ANY(string_to_array(p.codes,',')))
 GROUP BY x.line_code
), added AS (
 SELECT x.line_code machine,sum(x.thoi_gian_dung) minutes
 FROM public.mes_oi_allocation_stop_line x JOIN selected s ON s.machine=x.line_code CROSS JOIN period p
 WHERE NOT (x.ma_loi=ANY(string_to_array(p.codes,','))) AND x.start_date+x.start_time BETWEEN p.lo AND p.hi
 GROUP BY x.line_code
), components AS (
 SELECT b.*,p.lo,p.hi,extract(epoch FROM (p.hi-p.lo))/60-coalesce(a.load_reduction,s.filtered_min,0) potential,
 b.working-coalesce(s.all_min,0)+coalesce(d.minutes,0) actual
 FROM by_machine b CROSS JOIN period p LEFT JOIN stops s USING(machine)
 LEFT JOIN allocated a USING(machine) LEFT JOIN added d USING(machine)
), ratios AS (
 SELECT *,coalesce(100*actual/nullif(potential,0),0) a_pct,
 coalesce(100*(ok_min+ng_min+shot_min)/nullif(actual,0),0) p_pct,
 coalesce(100*ok_min/nullif(ok_min+ng_min,0),0) q_pct FROM components
)
SELECT machine, potential AS potential_minutes, actual AS actual_minutes,
       ok_min AS theoretical_ok_minutes, ng_min AS theoretical_ng_minutes,
       shot_min AS skipped_shot_minutes, ok_count AS packed_ok_quantity,
       a_pct AS availability_pct, p_pct AS performance_pct, q_pct AS quality_pct,
       a_pct*p_pct*q_pct/10000 AS oee_pct
FROM ratios ORDER BY machine LIMIT %s
