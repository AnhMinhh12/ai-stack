-- 3SERP TonTheoViTri, grouped by material and location within one selected warehouse.
WITH parameters AS (
    SELECT upper(trim(%s::text)) AS warehouse, %s::date AS date_from,
           %s::date AS date_to
), scope AS (
    SELECT p.*, k.ma_dvcs AS branch, k.ql_vi_tri_yn AS tracks_locations,
           public.sys_getstartdate(p.date_from) AS fiscal_start
    FROM parameters p JOIN public.dmkho k ON k.ma_kho = p.warehouse
    JOIN public.userinfo u ON u.user_id = %s
    WHERE (coalesce(u.is_super, 0) = 1 OR (
          string_to_array(coalesce(nullif(k.ds_ma_dvcs, ''), k.ma_dvcs, ''), ',')
              && string_to_array(coalesce(u.ds_branchs, ''), ',')
          AND (coalesce(u.ds_stocks, '') = '' OR k.ma_kho = ANY(string_to_array(u.ds_stocks, ',')))))
      AND p.date_from <= p.date_to
      AND p.date_to <= current_date
      AND extract(year FROM p.date_from) = extract(year FROM p.date_to)
), components AS (
    SELECT o.ma_vt, o.ma_vi_tri, sum(o.ton00) AS opening, 0 AS receipts,
           0 AS issues, sum(o.ton00) AS closing
    FROM public.cdbsp o JOIN scope p ON p.warehouse = o.ma_kho
    WHERE o.ma_kho = upper(trim(%s::text)) AND o.nam = extract(year FROM p.fiscal_start)

      AND EXISTS (SELECT 1 FROM public.dmvitri v WHERE v.ma_vi_tri = o.ma_vi_tri)
      AND (p.tracks_locations OR EXISTS (SELECT 1 FROM public.dmvt v WHERE v.ma_vt = o.ma_vt AND v.lo_yn <> 0))
    GROUP BY o.ma_vt, o.ma_vi_tri

    UNION ALL

    SELECT m.ma_vt, m.ma_vi_tri,
           coalesce(sum(m.sl_nhap - m.sl_xuat) FILTER (
               WHERE m.ngay_ct < p.date_from AND (p.tracks_locations OR i.lo_yn <> 0)), 0),
           coalesce(sum(m.sl_nhap) FILTER (WHERE m.ngay_ct >= p.date_from AND p.tracks_locations), 0),
           coalesce(sum(m.sl_xuat) FILTER (WHERE m.ngay_ct >= p.date_from AND p.tracks_locations), 0),
           coalesce(sum(m.sl_nhap - m.sl_xuat) FILTER (WHERE p.tracks_locations), 0)
    FROM public.ct70bsp m JOIN scope p ON p.warehouse = m.ma_kho
    LEFT JOIN public.dmvt i ON i.ma_vt = m.ma_vt
    WHERE m.ma_kho = upper(trim(%s::text)) AND m.ngay_ct BETWEEN p.fiscal_start AND p.date_to

      AND EXISTS (SELECT 1 FROM public.dmvitri v WHERE v.ma_vi_tri = m.ma_vi_tri)
      AND EXISTS (SELECT 1 FROM public.ct70 d WHERE d.stt_rec = m.stt_rec AND d.ma_dvcs2 = p.branch)
    GROUP BY m.ma_vt, m.ma_vi_tri
), balances AS (
    SELECT ma_vt, ma_vi_tri, sum(opening) AS ton_dau, sum(receipts) AS sl_nhap,
           sum(issues) AS sl_xuat, sum(closing) AS ton_cuoi
    FROM components
    GROUP BY ma_vt, ma_vi_tri
    HAVING abs(sum(opening)) + abs(sum(receipts)) + abs(sum(issues)) + abs(sum(closing)) <> 0
)
SELECT trim(b.ma_vt) AS ma_vt, trim(b.ma_vi_tri) AS ma_vi_tri, trim(i.dvt) AS dvt,
       b.ton_dau, b.sl_nhap, b.sl_xuat, b.ton_cuoi, count(*) OVER () AS total_lines
FROM balances b LEFT JOIN public.dmvt i ON i.ma_vt = b.ma_vt
ORDER BY b.ma_vt, b.ma_vi_tri
LIMIT %s
