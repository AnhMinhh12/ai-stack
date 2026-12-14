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
SELECT s.machine, a.material_code AS material, a.ma_lo AS lot, a.ma_lo_ncc AS supplier_lot, nullif(trim(a.dvt), '') AS unit,
       sum(a.sl_su_dung) AS used_quantity, sum(a.sl_thuhoi_sudung) AS returned_quantity
FROM scope s
JOIN public.mes_oi_material a ON a.machine_code = s.machine
WHERE a.tem_chuyentiep_yn IN (0, 1)
  AND EXISTS (
      SELECT 1 FROM public.mes_oi_confirm h
      WHERE h.id_oi = a.id_oi AND h.machine_code = s.machine AND h.mes_scheduling_code <> ''
        AND h.create_date BETWEEN s.date_from AND s.date_to AND h.end_date <= s.date_to
  )
GROUP BY s.machine, a.material_code, a.ma_lo, a.ma_lo_ncc, nullif(trim(a.dvt), '')
ORDER BY a.material_code, a.ma_lo, a.ma_lo_ncc, unit LIMIT %s
