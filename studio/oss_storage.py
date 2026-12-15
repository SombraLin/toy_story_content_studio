"""Aliyun OSS pre-signed URL helper (pure Python standard library)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from urllib.parse import quote

DEFAULT_OSS_CONFIG = Path(
    os.environ.get("STUDIO_OSS_CONFIG", "/etc/toy_story_content_studio/oss.json")
)

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_ALLOWED_CONTENT_TYPES = {
    "application/octet-stream",
    "audio/mpeg",
    "audio/mp4",
    "audio/wav",
    "audio/x-wav",
    "audio/aac",
    "audio/ogg",
    "text/plain",
    "application/json",
}


class OssConfigError(RuntimeError):
    """Raised when OSS configuration is missing or malformed."""


class OssStorage:
    """Minimal Aliyun OSS pre-signed URL signer using OSS V1 query auth."""

    def __init__(
        self,
        *,
        bucket: str,
        endpoint: str,
        access_key_id: str,
        access_key_secret: str,
        scheme: str = "https",
    ) -> None:
        self.bucket = bucket.strip()
        self.endpoint = endpoint.strip().removeprefix("https://").removeprefix("http://").strip("/")
        self.access_key_id = access_key_id.strip()
        self.access_key_secret = access_key_secret.strip()
        self.scheme = scheme
        if not (self.bucket and self.endpoint and self.access_key_id and self.access_key_secret):
            raise OssConfigError("OSS 配置不完整（需要 bucket / endpoint / access_key_id / access_key_secret）")

    @classmethod
    def from_file(cls, path: Path | str | None = None) -> "OssStorage":
        cfg_path = Path(path) if path else Path(
            os.environ.get("STUDIO_OSS_CONFIG", str(DEFAULT_OSS_CONFIG))
        )
        if not cfg_path.exists():
            raise OssConfigError(f"OSS 配置文件不存在: {cfg_path}")
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise OssConfigError(f"OSS 配置文件读取失败: {exc}") from exc
        if not isinstance(data, dict):
            raise OssConfigError("OSS 配置文件格式错误")
        return cls(
            bucket=str(data.get("bucket", "")),
            endpoint=str(data.get("endpoint", "")),
            access_key_id=str(data.get("access_key_id", "")),
            access_key_secret=str(data.get("access_key_secret", "")),
            scheme=str(data.get("scheme", "https")),
        )

    @classmethod
    def load_optional(cls, path: Path | str | None = None) -> "OssStorage | None":
        try:
            return cls.from_file(path)
        except OssConfigError:
            return None

    def object_url(self, object_key: str) -> str:
        clean_key = object_key.lstrip("/")
        return f"{self.scheme}://{self.bucket}.{self.endpoint}/{quote(clean_key, safe='/-_.~')}"

    def put_file(
        self,
        object_key: str,
        file_path: Path | str,
        *,
        content_type: str = "application/octet-stream",
        timeout: int = 60,
    ) -> dict[str, object]:
        path = Path(file_path)
        payload = path.read_bytes()
        signed = self.presign_put(object_key, content_type=content_type, expires_in=max(900, timeout * 2))
        req = urllib.request.Request(
            str(signed["url"]),
            data=payload,
            method="PUT",
            headers=dict(signed["headers"]),
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status not in (200, 201):
                raise RuntimeError(f"OSS 上传返回异常状态码: {resp.status}")
            etag = (resp.headers.get("ETag") or "").strip('"')
        return {
            "bucket": self.bucket,
            "endpoint": self.endpoint,
            "object_key": object_key.lstrip("/"),
            "oss_url": self.object_url(object_key),
            "size": len(payload),
            "etag": etag,
        }

    def delete_object(self, object_key: str, *, timeout: int = 15) -> bool:
        url, _ = self._presign("DELETE", object_key, content_type="", expires_in=900)
        req = urllib.request.Request(url, method="DELETE")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status in (200, 204)
        except urllib.error.HTTPError as exc:
            return exc.code == 404

    def get_bytes(self, object_key: str, *, timeout: int = 60) -> bytes:
        url, _ = self._presign("GET", object_key, content_type="", expires_in=max(900, timeout * 2))
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if resp.status != 200:
                raise RuntimeError(f"OSS 下载返回异常状态码: {resp.status}")
            return resp.read()

    @staticmethod
    def owner_prefix(owner: str) -> str:
        digest = hashlib.sha256(owner.encode("utf-8")).hexdigest()[:16]
        return f"oss-test/{digest}/"

    @classmethod
    def build_test_key(cls, owner: str, filename: str = "sample.bin") -> str:
        base = Path(filename or "sample.bin").name
        safe = _SAFE_FILENAME_RE.sub("_", base).strip("._") or "sample.bin"
        safe = safe[:80]
        return f"{cls.owner_prefix(owner)}{uuid.uuid4().hex}_{safe}"

    @classmethod
    def validate_test_key(cls, owner: str, object_key: str) -> str:
        key = str(object_key or "").strip()
        prefix = cls.owner_prefix(owner)
        if not key.startswith(prefix) or ".." in key or "//" in key or "\\" in key:
            raise ValueError("非法的 OSS 对象路径")
        if any(ord(ch) < 32 for ch in key):
            raise ValueError("OSS 对象路径包含非法字符")
        return key

    @staticmethod
    def normalize_content_type(content_type: str | None) -> str:
        ct = str(content_type or "").split(";")[0].strip().lower()
        if not ct:
            return "application/octet-stream"
        if ct not in _ALLOWED_CONTENT_TYPES:
            return "application/octet-stream"
        return ct

    def _presign(
        self,
        method: str,
        object_key: str,
        *,
        content_type: str = "",
        expires_in: int = 600,
    ) -> tuple[str, int]:
        clean_key = object_key.lstrip("/")
        if not clean_key or ".." in clean_key:
            raise ValueError("非法的 object_key")
        ttl = max(30, min(int(expires_in), 3600))
        expires = int(time.time()) + ttl
        canonical_resource = f"/{self.bucket}/{clean_key}"
        string_to_sign = f"{method}\n\n{content_type}\n{expires}\n{canonical_resource}"
        signature = base64.b64encode(
            hmac.new(
                self.access_key_secret.encode("utf-8"),
                string_to_sign.encode("utf-8"),
                hashlib.sha1,
            ).digest()
        ).decode("ascii")
        quoted_key = quote(clean_key, safe="/-_.~")
        url = (
            f"{self.scheme}://{self.bucket}.{self.endpoint}/{quoted_key}"
            f"?OSSAccessKeyId={quote(self.access_key_id, safe='')}"
            f"&Expires={expires}"
            f"&Signature={quote(signature, safe='')}"
        )
        return url, expires

    def presign_put(
        self,
        object_key: str,
        *,
        content_type: str | None = None,
        expires_in: int = 600,
    ) -> dict[str, object]:
        ct = self.normalize_content_type(content_type)
        url, expires = self._presign("PUT", object_key, content_type=ct, expires_in=expires_in)
        return {
            "bucket": self.bucket,
            "object_key": object_key.lstrip("/"),
            "method": "PUT",
            "url": url,
            "headers": {"Content-Type": ct},
            "expires_at": expires,
        }

    def presign_get(
        self,
        object_key: str,
        *,
        expires_in: int = 600,
    ) -> dict[str, object]:
        url, expires = self._presign("GET", object_key, content_type="", expires_in=expires_in)
        return {
            "bucket": self.bucket,
            "object_key": object_key.lstrip("/"),
            "method": "GET",
            "url": url,
            "expires_at": expires,
        }
