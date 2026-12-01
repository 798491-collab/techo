"""统一时区工具：全站发布/展示时间统一按东八区（Asia/Shanghai）。

背景：容器镜像（python:3.10-slim）未设 TZ 时 datetime.now() 返回 UTC（比北京时间
慢 8 小时），曾导致「发布时间设为当天 → 前台 publish_at <= now() 过滤不通过 →
内容当天不显示」。本模块用 zoneinfo 强制取北京时间（系统缺 zoneinfo 数据时由
requirements.txt 里的 tzdata 包兜底），并与 deploy-*.yaml 的 TZ=Asia/Shanghai
环境变量构成双保险。
"""
from __future__ import annotations

from datetime import datetime

try:
    from zoneinfo import ZoneInfo
    _CN = ZoneInfo("Asia/Shanghai")
except Exception:  # pragma: no cover - 极端环境（无任何时区数据）退回本地时间
    _CN = None


def local_now() -> datetime:
    """当前北京时间（naive datetime，与数据库 DateTime 列存的本地时间口径一致）。"""
    if _CN is not None:
        return datetime.now(_CN).replace(tzinfo=None)
    return datetime.now()
