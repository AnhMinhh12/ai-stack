-- MES_BATCH_REPORT mes_skipped_shots_period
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
SELECT s.machine,a.date0 AS day,a.product_code AS product,a.error_code AS reason,
            sum(a.quantity) AS shots,sum(a.quantity_product) AS pieces
     FROM scope s JOIN public.mes_oi_bo_shot a ON a.machine_code=s.machine
     WHERE a.date0 BETWEEN s.date_from AND s.date_to
     GROUP BY s.machine,a.date0,a.product_code,a.error_code
     ORDER BY day DESC,product,reason LIMIT %s
