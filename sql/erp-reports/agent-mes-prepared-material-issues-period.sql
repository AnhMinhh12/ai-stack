-- MES_BATCH_REPORT mes_prepared_material_issues_period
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
), labels AS (
         SELECT s.machine,a.id_oi,a.mes_scheduling_code AS work_order,a.material_code AS material,
                a.seri,max(a.create_date) AS day,max(a.ma_lo) AS lot,max(a.so_luong) AS quantity
         FROM scope s JOIN public.mes_oi_material_prepare a ON a.machine_code=s.machine
         WHERE a.create_date BETWEEN s.date_from AND s.date_to
         GROUP BY s.machine,a.id_oi,a.mes_scheduling_code,a.material_code,a.seri
     )
     SELECT machine,day,work_order,material,lot,count(*) AS label_count,sum(quantity) AS issued_quantity
     FROM labels GROUP BY machine,day,work_order,material,lot
     ORDER BY day DESC,work_order,material,lot LIMIT %s
