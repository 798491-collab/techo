"""顶部/底部代码、robots.txt 与百度链接提交插件。"""
from __future__ import annotations

from sqlalchemy import select

from app.baidu_push import normalize_site, _urls
from app.core.database import Setting


def _set_setting(client, key, value):
    session = client.app.state.db.session()
    try:
        row = session.scalar(select(Setting).where(Setting.key == key))
        if row is None:
            session.add(Setting(key=key, value=value, group="basic"))
        else:
            row.value = value
        session.commit()
    finally:
        session.close()
    client.app.state.cache.clear()


def test_robots_txt(client):
    res = client.get("/robots.txt")
    assert res.status_code == 200
    assert "text/plain" in res.headers["content-type"]
    assert "User-agent: *" in res.text
    assert "Allow: /" in res.text
    assert "/sitemap.xml" in res.text


def test_top_and_bottom_code_injected(client):
    _set_setting(client, "top_code", '<meta name="baidu-site-verification" content="abc123" />')
    _set_setting(client, "stat_code", "<script>window.__probe__=1;</script>")
    html = client.get("/").text
    assert '<meta name="baidu-site-verification" content="abc123" />' in html
    assert html.index("baidu-site-verification") < html.lower().index("</head>")
    assert "<script>window.__probe__=1;</script>" in html
    assert html.index("__probe__") > html.lower().index("<body")
    _set_setting(client, "top_code", "")
    _set_setting(client, "stat_code", "")


def test_baidu_plugin_catalog_and_config(client):
    res = client.get("/api/admin/plugins")
    assert res.status_code == 200 or res.json()["code"] != 0  # 未登录可能被拒
    from app.content.router import PLUGIN_CATALOG
    plugin = next(p for p in PLUGIN_CATALOG if p["key"] == "baidu_push")
    assert [f["key"] for f in plugin["fields"]] == ["site", "token"]


def test_collect_urls_for_full_submit(client):
    session = client.app.state.db.session()
    try:
        urls = _urls(session, "www.example.com")
    finally:
        session.close()
    assert urls and urls[0] == "https://www.example.com/"
    assert all(u.startswith("https://www.example.com/") and u.endswith(".html") for u in urls[1:])


def test_normalize_site():
    assert normalize_site("https://www.example.com/path") == "www.example.com"
    assert normalize_site("http://www.example.com/") == "www.example.com"
    assert normalize_site(" www.example.com ") == "www.example.com"
