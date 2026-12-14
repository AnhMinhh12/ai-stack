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
SELECT s.machine, a.date0 AS preparation_day, a.id_cbsx AS preparation_id,
       a.mes_scheduling_code AS work_order, c.ver AS record_version,
       CASE WHEN jsonb_typeof(c.data_document::jsonb) = 'array' THEN jsonb_array_length(c.data_document::jsonb) END AS document_items,
       CASE WHEN jsonb_typeof(c.data_tools::jsonb) = 'array' THEN jsonb_array_length(c.data_tools::jsonb) END AS tool_items,
       CASE WHEN jsonb_typeof(c.data_material::jsonb) = 'array' THEN jsonb_array_length(c.data_material::jsonb) END AS material_items,
       round((extract(epoch FROM ((c.date0 + c.time0) - (a.date0 + a.time0))) / 60)::numeric, 2) AS preparation_minutes
FROM scope s JOIN public.new_oi_cbsx a ON a.line_code = s.machine AND a.date0 BETWEEN s.date_from AND s.date_to
JOIN LATERAL (
    SELECT d.ver, d.date0, d.time0, d.data_document, d.data_tools, d.data_material
    FROM public.new_oi_cbsxct d WHERE d.id_cbsx = a.id_cbsx
    ORDER BY d.ver DESC NULLS LAST, d.date0 DESC NULLS LAST, d.time0 DESC NULLS LAST LIMIT 1
) c ON true
ORDER BY a.date0 DESC, a.time0 DESC, a.id_cbsx LIMIT %s
