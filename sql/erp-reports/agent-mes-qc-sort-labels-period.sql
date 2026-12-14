-- MES_BATCH_REPORT mes_qc_sort_labels_period
WITH parameters AS (
    SELECT %s::date AS date_from, %s::date AS date_to, %s::integer AS user_id,
           upper(trim(%s::text)) AS branch, upper(trim(%s::text)) AS material
), scope AS (
    SELECT p.*
    FROM parameters p JOIN public.userinfo u USING (user_id)
    WHERE p.date_to BETWEEN p.date_from AND p.date_from + 30
      AND (coalesce(u.is_super, 0) = 1
           OR p.branch = ANY(string_to_array(coalesce(u.ds_branchs, ''), ',')))
), labeled AS (
    SELECT s.branch,
           s.material,
           b.so_ct AS document,
           b.ngay_ct AS doc_date,
           b.serial,
           b.so_luong,
           CASE
               WHEN EXISTS (SELECT 1 FROM public.cttchhok o WHERE o.stt_rec = b.stt_rec AND o.serial = b.serial) THEN 'OK'
               WHEN EXISTS (SELECT 1 FROM public.cttchhsering n WHERE n.stt_rec = b.stt_rec AND n.serial = b.serial) THEN 'NG'
               ELSE 'CHUA_PHAN_LOAI'
           END AS sort_status
    FROM scope s
    JOIN public.phtchh a ON a.ma_dvcs = s.branch
    JOIN public.cttchhct b ON b.stt_rec = a.stt_rec AND b.ma_vt = s.material
    WHERE a.date0 BETWEEN s.date_from AND s.date_to
)
SELECT l.branch,
       l.material,
       l.document,
       l.doc_date,
       l.sort_status,
       count(*) AS label_count,
       sum(l.so_luong) AS total_quantity
FROM labeled l
GROUP BY l.branch, l.material, l.document, l.doc_date, l.sort_status
ORDER BY l.doc_date, l.document, l.sort_status
LIMIT %s
