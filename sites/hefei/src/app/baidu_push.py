"""百度链接提交插件：配置 site / token；内容发布后异步推送 URL，不阻塞发布。

配置存于 Setting：plugin_baidu_push_state / plugin_baidu_push_config。
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request as _Request, urlopen as _urlopen

from sqlalchemy import select

from app.core.database import Category, Content, Setting
from app.core.timeutil import local_now

logger = logging.getLogger("pysite")

PLUGIN_KEY = "baidu_push"
API = "http://data.zz.baidu.com/urls"
BATCH = 1000


def _cfg(db):
    row = db.scalar(select(Setting).where(Setting.key == f"plugin_{PLUGIN_KEY}_state"))
    enabled = bool(row and row.value == "enabled")
    cfg = {}
    row = db.scalar(select(Setting).where(Setting.key == f"plugin_{PLUGIN_KEY}_config"))
    if row:
        try:
            cfg = json.loads(row.value) or {}
        except (ValueError, TypeError):
            cfg = {}
    return enabled, cfg if isinstance(cfg, dict) else {}


def normalize_site(site: str) -> str:
    site = str(site or "").strip()
    for prefix in ("https://", "http://"):
        if site.lower().startswith(prefix):
            site = site[len(prefix):]
    return site.strip().split("/")[0].strip()


def _urls(db, site: str, content_ids=None):
    from app.pages.resolve import category_url, content_url, valid_slug

    base = f"https://{site}"
    ids = None
    if content_ids is not None:
        ids = {int(i) for i in content_ids if str(i).isdigit()}
    stmt = select(Content).where(Content.deleted_at.is_(None), Content.status == "publish")
    if ids is not None:
        stmt = stmt.where(Content.id.in_(ids)) if ids else stmt.where(Content.id < 0)
    rows = db.scalars(stmt).all()
    cats = db.scalars(select(Category).where(Category.deleted_at.is_(None), Category.status == 1)).all()
    by_id = {int(c.id): c for c in cats}
    out = []
    if ids is None:
        out.append(base + "/")
        for c in cats:
            if valid_slug(c.slug or ""):
                out.append(base + category_url(c.slug))
    for row in rows:
        if row.publish_at and row.publish_at > local_now():
            continue
        cat = by_id.get(int(row.category_id or 0))
        if cat and valid_slug(cat.slug or ""):
            out.append(base + content_url(cat.slug, row.id))
    return out


def _push(site, token, urls):
    api = f"{API}?site={quote(site, safe='')}&token={quote(token, safe='')}"
    req = _Request(api, data="\n".join(urls).encode("utf-8"),
                   headers={"Content-Type": "text/plain"}, method="POST")
    try:
        with _urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"百度返回 HTTP {exc.code}: {raw[:200]}") from exc
    try:
        return json.loads(raw)
    except ValueError:
        return {"raw": raw[:300]}


def _push_many(site, token, urls):
    urls = [str(u).strip() for u in urls if str(u or "").strip()]
    summary = {"total": len(urls), "success": 0, "remain": None, "batches": 0, "errors": []}
    for i in range(0, len(urls), BATCH):
        chunk = urls[i:i + BATCH]
        try:
            res = _push(site, token, chunk)
            summary["batches"] += 1
            summary["success"] += int(res.get("success") or 0)
            if res.get("remain") is not None:
                summary["remain"] = res.get("remain")
            for key in ("not_same_site", "not_valid"):
                if res.get(key):
                    summary["errors"].append(f"{key}: {len(res[key])} 条")
        except Exception as exc:  # noqa: BLE001
            summary["errors"].append(f"第 {i // BATCH + 1} 批失败: {exc}")
    return summary


def submit_all(db, site=None, token=None):
    """后台「全量提交」：同步执行并返回结果摘要。"""
    enabled, cfg = _cfg(db)
    site = normalize_site(site or cfg.get("site"))
    token = str(token or cfg.get("token") or "").strip()
    if not enabled:
        return {"ok": False, "msg": "请先启用百度链接提交插件"}
    if not site or not token:
        return {"ok": False, "msg": "请先在插件配置中填写 site 和 token"}
    urls = _urls(db, site)
    if not urls:
        return {"ok": True, "msg": "没有可提交的 URL", "total": 0, "success": 0}
    summary = _push_many(site, token, urls)
    summary["ok"] = bool(summary["success"]) or not summary["errors"]
    extra = f"，失败 {len(summary['errors'])} 批" if summary["errors"] else ""
    summary["msg"] = f"共提交 {summary['total']} 条，成功 {summary['success']} 条{extra}"
    return summary


def push_async(app, content_ids=None, full=False):
    """异步推送，绝不阻塞发布请求；失败只写日志。"""
    def worker():
        session = None
        try:
            session = app.state.db.session()
            enabled, cfg = _cfg(session)
            if not enabled:
                return
            site = normalize_site(cfg.get("site"))
            token = str(cfg.get("token") or "").strip()
            if not site or not token:
                return
            urls = _urls(session, site, None if full else content_ids)
            summary = _push_many(site, token, urls)
            logger.info("百度链接提交：提交 %s 条，成功 %s，错误 %s",
                        summary["total"], summary["success"], summary["errors"])
        except Exception:
            logger.exception("百度链接提交异步任务失败")
        finally:
            if session is not None:
                session.close()

    threading.Thread(target=worker, daemon=True, name="baidu-push").start()
