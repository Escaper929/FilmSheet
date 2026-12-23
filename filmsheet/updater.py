# -*- coding: utf-8 -*-
"""检查 GitHub Releases 上是否有新版本。

只做「检查 + 返回信息」：不下载、不替换任何文件。网络请求全部走标准库
urllib，超时短，失败统一抛 UpdateError（带可直接展示给用户的中文原因）。
"""
from dataclasses import dataclass
import json
import os
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from filmsheet._version import __VERSION__

REPO = "Escaper929/FilmSheet"
RELEASES_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
DEFAULT_TIMEOUT = 6.0


class UpdateError(Exception):
    """检查更新失败（网络、接口或数据格式），消息可直接展示给用户。"""


@dataclass(frozen=True)
class ReleaseInfo:
    current: str
    latest: str
    has_update: bool
    release_url: str
    notes: str = ""
    published_at: str = ""


def parse_version(value) -> tuple:
    """把 "v1.36" / "1.37.0" 解析成可比较的数字元组；非数字后缀忽略。"""
    if isinstance(value, (tuple, list)):
        return tuple(int(part) for part in value)
    text = str(value or "").strip()
    if text[:1] in ("v", "V"):
        text = text[1:]
    parts = []
    for piece in re.split(r"[.\-+_ ]+", text):
        match = re.match(r"\d+", piece)
        if not match:
            break
        parts.append(int(match.group()))
    return tuple(parts)


def is_newer(latest, current) -> bool:
    """latest 是否比 current 新；1.36 与 1.36.0 视为相同。"""
    left, right = parse_version(latest), parse_version(current)
    width = max(len(left), len(right))
    left = left + (0,) * (width - len(left))
    right = right + (0,) * (width - len(right))
    return left > right


def _api_url():
    # 允许用环境变量指到镜像 / 测试端点；默认直连 GitHub。
    return os.environ.get("FILMSHEET_UPDATE_API") or RELEASES_API


def _http_error_message(exc: HTTPError) -> str:
    code = getattr(exc, "code", None)
    if code == 403:
        return "GitHub 接口访问受限（可能触发频率限制），请稍后再试"
    if code == 404:
        return "尚未找到发布版本信息"
    if code:
        return f"更新服务器返回错误（HTTP {code}）"
    return "更新服务器返回错误"


def fetch_latest_release(timeout=DEFAULT_TIMEOUT, api_url=None) -> dict:
    """请求最新 Release，返回解析后的字段；失败抛 UpdateError。"""
    url = api_url or _api_url()
    request = Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": f"FilmSheet/{__VERSION__}",
    })
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read(512 * 1024)
    except HTTPError as exc:
        raise UpdateError(_http_error_message(exc)) from exc
    except (URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", None) or exc
        raise UpdateError(f"无法连接 GitHub 检查更新（{reason}）") from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise UpdateError("更新信息格式无法解析") from exc
    if not isinstance(data, dict):
        raise UpdateError("更新信息格式无法解析")
    tag = data.get("tag_name")
    if not isinstance(tag, str) or not tag.strip():
        raise UpdateError("发布信息缺少版本号")
    latest = tag.strip()
    if latest[:1] in ("v", "V"):
        latest = latest[1:]
    release_url = data.get("html_url")
    if not isinstance(release_url, str) or not release_url.strip():
        release_url = RELEASES_PAGE
    notes = data.get("body")
    if not isinstance(notes, str):
        notes = ""
    published_at = data.get("published_at")
    if not isinstance(published_at, str):
        published_at = ""
    return {
        "version": latest,
        "release_url": release_url,
        "notes": notes,
        "published_at": published_at,
    }


def check_for_update(current=None, timeout=DEFAULT_TIMEOUT) -> ReleaseInfo:
    """对比当前版本与 GitHub 最新 Release。current 默认取 filmsheet._version。"""
    latest_data = fetch_latest_release(timeout=timeout)
    current_version = str(__VERSION__ if current is None else current).strip()
    latest = latest_data["version"]
    return ReleaseInfo(
        current=current_version,
        latest=latest,
        has_update=is_newer(latest, current_version),
        release_url=latest_data["release_url"],
        notes=latest_data["notes"],
        published_at=latest_data["published_at"],
    )
