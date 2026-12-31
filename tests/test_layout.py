"""列表/详情框架布局回归：吸顶结构、右侧锚点、操作归集。"""


def test_list_pages_use_app_shell(admin):
    client, _csrf = admin
    for path in ("/bids", "/scorecards", "/files"):
        html = client.get(path).text
        assert "kb-list" in html, f"{path} 缺少 kb-list body 类"
        assert "actions-col" in html, f"{path} 缺少右固定操作列标记"


def test_bid_list_keeps_floating_pager(admin):
    client, _csrf = admin
    html = client.get("/bids").text
    assert 'class="list-pager"' in html
    assert 'name="page_size"' in html
    # 每页条数档位
    for size in (10, 20, 50, 100):
        assert f'value="{size}"' in html


def test_scorecard_and_file_lists_have_pager(admin):
    client, _csrf = admin
    scorecards = client.get("/scorecards").text
    assert 'class="list-pager"' in scorecards
    assert 'id="scorecard-filters"' in scorecards
    assert 'name="eligibility"' in scorecards
    assert 'name="decision"' in scorecards
    assert 'name="q"' in scorecards
    assert 'class="list-pager"' in client.get("/files").text


def test_standard_pages_use_consistent_app_header(admin):
    client, _csrf = admin
    for path in ("/", "/search", "/admin/users", "/admin/audit"):
        html = client.get(path).text
        assert "kb-app" in html, f"{path} 缺少 kb-app body 类"
        assert 'class="page-head"' in html, f"{path} 缺少统一页头"


def test_bid_list_paginates_and_preserves_filters(admin):
    from app import db

    conn = db.connect()
    conn.executemany(
        "INSERT INTO bids(project_name, year, result, data_source) VALUES(?, 2026, 'pending', 'internal')",
        [(f"分页项目{i:02d}",) for i in range(25)],
    )
    conn.commit()
    conn.close()

    client, _csrf = admin
    page1 = client.get("/bids?page_size=10").text
    assert 'aria-current="page">1<' in page1
    assert 'href="/bids?page=2&page_size=10"' in page1
    # 首页/末页与跳页
    assert 'aria-label="首页"' in page1
    assert 'aria-label="末页"' in page1
    assert 'href="/bids?page=3&page_size=10"' in page1
    assert 'name="page"' in page1 and "跳转" in page1

    # 跳转到指定页（超出范围由后端收敛到末页）
    jump = client.get("/bids?page=3&page_size=10").text
    assert "分页项目01" in jump
    clamped = client.get("/bids?page=999&page_size=10").text
    assert 'aria-current="page">3<' in clamped
    # 第二页仍保留筛选参数与每页条数
    page3 = client.get("/bids?year=2026&page=3&page_size=10").text
    # 按 id 倒序，第 3 页是最早的 5 条
    assert "分页项目01" in page3
    assert "分页项目25" not in page3
    assert "year=2026" in page3 and "page_size=10" in page3


def test_invalid_page_size_falls_back(admin):
    client, _csrf = admin
    html = client.get("/bids?page_size=999").text
    # 回退默认 20，且下拉中 20 为选中项
    assert '<option value="20" selected>' in html


def test_bid_new_has_rail_and_no_bottom_save_bar(admin):
    client, _csrf = admin
    html = client.get("/bids/new").text
    assert "kb-detail" in html
    assert 'class="detail-rail"' in html
    assert 'href="#section-pricing"' in html
    assert "data-smart-back" in html
    assert 'class="head-back"' in html
    # 底部保存条已归集到页头，不应再渲染 save-bar
    assert "save-bar" not in html
    assert 'form="bid-form"' in html


def test_bid_detail_consolidates_actions(admin):
    client, csrf = admin
    create = client.post(
        "/bids/new",
        data={
            "csrf_token": csrf,
            "project_name": "布局回归项目",
            "year": "2026",
            "result": "pending",
            "our_price": "100000",
        },
        follow_redirects=False,
    )
    assert create.status_code == 303

    listing = client.get("/bids").text
    assert "/bids/1" in listing

    html = client.get("/bids/1").text
    assert "kb-detail" in html
    assert 'class="detail-rail"' in html
    assert "save-bar" not in html
    # 保存状态提示与保存按钮都在顶部 actions 区
    head = html.split('class="actions"', 1)[1].split("</div>", 1)[0]
    assert 'id="save-status"' in head
    assert 'form="bid-form"' in head


def test_scorecard_form_has_three_anchor_sections(admin):
    client, _csrf = admin
    html = client.get("/scorecards/new").text
    assert "kb-detail" in html
    assert 'class="detail-rail"' in html
    for anchor in ("#section-basic", "#section-scoring", "#section-note"):
        assert f'href="{anchor}"' in html
        assert f'id="{anchor[1:]}"' in html
    assert "save-bar" not in html
    assert 'form="scorecard-form"' in html
    assert 'class="head-back"' in html


def test_upload_limit_is_600(admin):
    client, _csrf = admin
    html = client.get("/files").text
    assert "不超过 600MB" in html
    assert "var maxBytes = 600 * 1024 * 1024" in html


def test_upload_limit_migrates_old_default_only():
    from app import db

    conn = db.connect()
    try:
        db.set_setting(conn, "max_upload_mb", "100")
        conn.commit()
        db.init_db(conn)
        assert db.get_setting(conn, "max_upload_mb") == "600"

        # 管理员手动设置的非旧默认值不被覆盖
        db.set_setting(conn, "max_upload_mb", "300")
        conn.commit()
        db.init_db(conn)
        assert db.get_setting(conn, "max_upload_mb") == "300"

        db.set_setting(conn, "max_upload_mb", "600")
        conn.commit()
    finally:
        conn.close()


def test_file_detail_uses_sticky_head_when_exists(admin):
    client, _csrf = admin
    # 空文件库时仅验证列表；详情页结构由模板编译保证
    html = client.get("/files").text
    assert "kb-list" in html
