import sys
from io import BytesIO
from pathlib import Path

import pytest
from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import stock_sheet_xlsx as sx


def item(n, cat="ไฟฟ้า", left=False, code=None):
    return {"code": code or f"E{n:03d}", "name": f"แมกเนติก Fuji SC-N{n} 220V", "have": str(n % 5), "unit": "ตัว", "left": left, "category": cat}


def many(n):
    cats = ["ไฟฟ้า", "ลูกปืน", "สายพาน", "เชื่อม-ตัด", "ปั๊ม-ซีล", "ใบเลื่อย", "โซ่"]
    out = []
    for k, c in enumerate(cats):
        out += [item(k * 100 + j, c, left=(c in ("เชื่อม-ตัด", "โซ่") and j % 2 == 0)) for j in range(n // len(cats))]
    return out


def load(data):
    return load_workbook(BytesIO(data)).active


def test_clean_rejects_nothing_and_cuts_long_text():
    with pytest.raises(ValueError):
        sx.clean([])
    with pytest.raises(ValueError):
        sx.clean("x")
    with pytest.raises(ValueError):
        sx.clean([{"name": "  "}])
    with pytest.raises(ValueError):
        sx.clean([item(1)] * (sx.MAX_ITEMS + 1))
    got = sx.clean([{"name": "ก" * 300, "code": "X" * 50, "category": ""}])[0]
    assert len(got["name"]) == 120 and len(got["code"]) == 12 and got["category"] == "ไม่มีหมวด" and got["left"] is False


def test_entries_put_a_band_before_each_category():
    rows = sx.entries(sx.clean([item(1), item(2), item(3, "ลูกปืน")]))
    assert [("band" if "band" in r else "item") for r in rows] == ["band", "item", "item", "band", "item"]
    assert rows[3]["band"] == "ลูกปืน"


def test_a_band_never_stands_alone_at_the_foot_and_a_category_carried_on_is_named_again():
    rows = sx.entries(sx.clean([item(1), item(2), item(3, "ลูกปืน"), item(4, "ลูกปืน"), item(5, "ลูกปืน")]))
    cols = sx.columns(rows, [4, 4, 4])
    # column 1: ไฟฟ้า band + 2 items = 3 rows; the ลูกปืน band needs 2 rows (itself + an item) and only 1 is left -> it moves on
    assert [("band" if "band" in r else "item") for r in cols[0]] == ["band", "item", "item"]
    assert cols[1][0] == {"band": "ลูกปืน"}
    rows = sx.entries(sx.clean([item(k) for k in range(6)]))
    cols = sx.columns(rows, [4, 4])
    assert cols[1][0] == {"band": "ไฟฟ้า", "cont": True}
    assert sx.columns(rows, [2, 2]) is None


def test_plan_uses_the_fewest_pages_and_refuses_too_many():
    pages, h = sx.plan(sx.entries(sx.clean(many(140))), 120, 50, 140)
    assert all(len(p) == 2 for p in pages) and sx.ROW_MIN <= h <= sx.ROW_MAX
    assert sum(1 for p in pages for c in p for r in c if "item" in r) == 140
    fewer, _ = sx.plan(sx.entries(sx.clean(many(20))), 120, 50, 140)
    assert len(fewer) == 1 < len(pages)
    with pytest.raises(ValueError):
        sx.plan(sx.entries(sx.clean(many(sx.MAX_ITEMS))), 120, 50, 140)


def test_columns_skip_a_column_with_no_room():
    rows = sx.entries(sx.clean([item(k) for k in range(3)]))
    cols = sx.columns(rows, [3, 0, 1, 4])
    assert [len(c) for c in cols] == [3, 0, 0, 2] and cols[3][0] == {"band": "ไฟฟ้า", "cont": True}


def test_every_item_is_printed_once_in_order_and_consumables_get_a_left_box():
    items = many(126)
    ws = load(sx.to_xlsx(items, "06/12/2569"))
    codes = []
    for row in ws.iter_rows():
        for c in row:
            if isinstance(c.value, str) and c.value[:1] == "E" and c.value[1:].isdigit():
                codes.append((c.column > len(sx.BLOCK), c.row, c.value))
    assert sorted(v for *_, v in codes) == sorted(i["code"] for i in items)
    # read column by column, page by page: the page's order
    brks = [b.id for b in ws.row_breaks.brk]
    page = lambda row: sum(1 for b in brks if row > b)
    order = [v for _, _, v in sorted(codes, key=lambda t: (page(t[1]), t[0], t[1]))]
    assert order == [i["code"] for i in items]
    values = [c.value for row in ws.iter_rows() for c in row]
    assert values.count("เหลือ") == sum(1 for i in items if i["left"])
    assert "พิมพ์ 06/12/2569 · “มี” = จำนวนในระบบตอนพิมพ์" in values
    haves = [c for row in ws.iter_rows() for c in row if c.column in (3, 3 + len(sx.BLOCK) + 1) and isinstance(c.value, int)]
    assert haves and all(c.data_type == "n" for c in haves)                  # "มี" is a number, not text


def test_a4_landscape_pages_each_within_a_page_with_the_breaks_kept():
    ws = load(sx.to_xlsx(many(126)))
    assert ws.page_setup.orientation == "landscape" and int(ws.page_setup.paperSize) == int(ws.PAPERSIZE_A4)
    assert ws.sheet_properties.pageSetUpPr.fitToPage and int(ws.page_setup.fitToWidth) == 1 and int(ws.page_setup.fitToHeight) == 0   # 1 wide, our breaks kept
    assert 90 <= sx.scale() <= 100
    brks = [b.id for b in ws.row_breaks.brk]
    assert len(brks) >= 1
    height = lambda a, z: sum(ws.row_dimensions[r].height or 15 for r in range(a, z + 1))
    last = int(ws.print_area[0].split("$")[-1]) if isinstance(ws.print_area, list) else int(str(ws.print_area).split("$")[-1])
    for a, z in zip([1] + [b + 1 for b in brks], brks + [last]):
        assert height(a, z) <= sx.page_pt() + 0.01
    values = [c.value for row in ws.iter_rows() for c in row if isinstance(c.value, str)]
    assert any(v.endswith(f"หน้า {len(brks) + 1}/{len(brks) + 1}") for v in values)


def test_black_white_and_grey_only():
    ws = load(sx.to_xlsx(many(30), burmese=True))
    for row in ws.iter_rows():
        for c in row:
            for rgb in (c.font.color.rgb if c.font and c.font.color else None, c.fill.fgColor.rgb if c.fill and c.fill.fill_type else None):
                if isinstance(rgb, str):
                    r, g, b = rgb[-6:-4], rgb[-4:-2], rgb[-2:]
                    assert r == g == b, (c.coordinate, rgb)


def test_a_name_typed_as_a_formula_stays_text():
    ws = load(sx.to_xlsx([{**item(1), "name": "=HYPERLINK(\"x\")"}]))
    cells = [c for row in ws.iter_rows() for c in row if c.value == "=HYPERLINK(\"x\")"]
    assert cells and all(c.data_type == "s" for c in cells)


def test_burmese_adds_its_lines_in_a_burmese_font():
    plain = [c.value for row in load(sx.to_xlsx(many(30))).iter_rows() for c in row if c.value]
    assert not any(isinstance(v, str) and any("က" <= ch <= "႟" for ch in v) for v in plain)
    ws = load(sx.to_xlsx(many(30), burmese=True))
    mm = [c for row in ws.iter_rows() for c in row if isinstance(c.value, str) and any("က" <= ch <= "႟" for ch in c.value)]
    assert any(c.value == sx.MY["title"] for c in mm) and any(c.value == sx.MY_CATS["ลูกปืน"] for c in mm)
    assert all(c.font.name == sx.MYF for c in mm)


def test_the_download_endpoint():
    from fastapi.testclient import TestClient

    from app import main
    old = main.settings.app_token
    object.__setattr__(main.settings, "app_token", "secret")
    try:
        c = TestClient(main.app)
        url = "/api/stock/sheet.xlsx"
        assert c.post(url, json={"items": [item(1)]}).status_code == 403
        assert c.post(url, json={"items": []}, headers={"X-App-Token": "secret"}).status_code == 422
        r = c.post(url, json={"items": many(40), "printed": "06/12/2569", "burmese": True}, headers={"X-App-Token": "secret"})
        assert r.status_code == 200 and r.headers["content-type"].startswith("application/vnd.openxmlformats")
        assert "06-12-2569.xlsx" in r.headers["content-disposition"]
        assert load(r.content)["A1"].value == "ใบเบิกอะไหล่ประจำสัปดาห์"
    finally:
        object.__setattr__(main.settings, "app_token", old)
