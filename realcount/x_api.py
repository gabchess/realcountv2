"""Bounded X API v2 requests using a supplied OAuth 2.0 user access token."""

from dataclasses import dataclass
from email.utils import parsedate_to_datetime
import http.client
import json
import re
from urllib.parse import urlencode


MAX_BODY = 4_194_304


class LiveError(ValueError):
    """An operator-facing refusal safe to print."""


class XError(LiveError):
    def __init__(self, message, status=None, reset=0, retry_after=0):
        super().__init__(message)
        self.status = status
        self.reset = reset
        self.retry_after = retry_after


def user_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,18}", value):
        raise LiveError("Expected a positive numeric X user ID (up to 19 digits).")
    return value


@dataclass(frozen=True)
class Response:
    status: int
    headers: dict
    body: bytes


def _chunked_body(stream):
    # HTTPResponse.read() tolerates EOF in trailers and skips the delimiter after chunk data.
    # Accept plain chunks with an empty trailer section; other framing is unsupported.
    body = bytearray()
    while True:
        line = stream.readline(128)
        if not re.fullmatch(rb"[0-9a-fA-F]+\r\n", line):
            raise XError("Invalid chunk header.")
        size = int(line, 16)
        if len(body) + size > MAX_BODY:
            raise XError("X response exceeds the size limit.")
        chunk = stream.read(size)
        if len(chunk) != size or stream.read(2) != b"\r\n":
            raise XError("Incomplete chunked response.")
        if size == 0:
            return bytes(body)
        body.extend(chunk)


def _complete_body(reply):
    lengths = reply.headers.get_all("Content-Length", [])
    encodings = reply.headers.get_all("Transfer-Encoding", [])
    if not reply.headers.defects:
        if not lengths and [value.lower() for value in encodings] == ["chunked"]:
            return _chunked_body(reply.fp)
        if not encodings and len(lengths) == 1 and re.fullmatch(r"[0-9]+", lengths[0]):
            size = int(lengths[0])
            if size <= MAX_BODY:
                body = reply.read(size)
                if len(body) == size:
                    return body
    raise XError("Incomplete or unsupported X response framing.")


class HTTPS:
    """One connection, one request. http.client does not follow redirects or retry."""
    def __init__(self, connection=http.client.HTTPSConnection):
        self.connection = connection

    def __call__(self, method, path, headers, body):
        conn = self.connection("api.x.com", timeout=15)
        try:
            conn.request(method, path, headers=headers, body=body)
            result = conn.getresponse()
            try:
                # Error status and cooldown take effect without reading the body.
                raw = _complete_body(result) if result.status == 200 else b""
                return Response(result.status, dict(result.headers.items()), raw)
            finally:
                result.close()
        finally:
            conn.close()


def _seconds(value):
    return int(value) if isinstance(value, str) and re.fullmatch(r"[0-9]{1,12}", value) else 0


def _http_date(value):
    if not isinstance(value, str) or len(value) > 100:
        return 0
    try:
        date = parsedate_to_datetime(value)
        return max(0, int(date.timestamp())) if date.tzinfo else 0
    except (ValueError, OverflowError, OSError):
        return 0


def _unique_object(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError
    return value


def _reject_constant(value):
    raise ValueError("Invalid JSON number")


# Profile, activity and guard fields the audit scores (B1). Per the X API v2 OpenAPI for
# GET /2/users/{id}/followers, most_recent_post_id is an expansion, not a user field, so the
# last post comes back in includes.posts with post.fields=created_at.
FOLLOWER_FIELDS = ("connection_status,created_at,description,profile_image_url,protected,"
                   "public_metrics,verified")
FOLLOWING_FIELDS = FOLLOWER_FIELDS + ",verified_type"
VERIFIED_TYPES = frozenset({"none", "blue", "business", "government"})
FOLLOWER_EXPANSIONS = "most_recent_post_id"
POST_FIELDS = "created_at"
PROFILE_STRINGS = ("created_at", "description", "profile_image_url", "most_recent_post_id")
CONNECTION_STATUS = frozenset({"following", "followed_by", "follow_request_sent", "follow_request_received",
                               "blocking", "muting"})
PUBLIC_METRICS = ("followers_count", "following_count", "post_count", "tweet_count", "listed_count")


def profile_facts(row):
    """Validated profile fields from one follower row. Absent fields stay absent."""
    facts = {}
    for key in PROFILE_STRINGS:
        value = row.get(key)
        if value is None:
            continue
        if (not isinstance(value, str) or len(value) > 4096
                or (key == "most_recent_post_id" and not (value.isdigit() and len(value) <= 20))):
            raise XError("Invalid X profile field on follower page.")
        facts[key] = value
    metrics = row.get("public_metrics")
    if metrics is not None:
        if not isinstance(metrics, dict) or any(type(v) is not int or v < 0 for v in metrics.values()):
            raise XError("Invalid X public metrics on follower page.")
        facts["public_metrics"] = {k: metrics[k] for k in PUBLIC_METRICS if k in metrics}
    return facts


def included_post_times(body):
    """Post id to created_at from includes.posts of a follower page."""
    includes = body.get("includes", {})
    if not isinstance(includes, dict):
        raise XError("Invalid X includes on follower page.")
    posts = includes.get("posts", includes.get("tweets", []))
    if not isinstance(posts, list):
        raise XError("Invalid X includes on follower page.")
    times = {}
    for post in posts:
        if (not isinstance(post, dict) or not isinstance(post.get("id"), str) or not post["id"].isdigit()
                or not isinstance(post.get("created_at"), str)):
            raise XError("Invalid X post in follower page includes.")
        times[post["id"]] = post["created_at"]
    return times


class XClient:
    def __init__(self, token, transport=None):
        if not isinstance(token, str) or not token or not token.isascii() or not token.isprintable() or " " in token:
            raise LiveError("Supply the required OAuth 2.0 user token.")
        self.token = token
        self.transport = transport if transport is not None else HTTPS()

    def _request(self, method, path, payload=None):
        headers = {"Authorization": "Bearer " + self.token, "Accept": "application/json"}
        body = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload, separators=(",", ":")).encode()
        try:
            reply = self.transport(method, path, headers, body)
        except Exception:
            raise XError("X request outcome is unknown (transport failure).") from None
        if reply.status != 200:
            headers = {k.lower(): v for k, v in reply.headers.items()}
            retry = headers.get("retry-after")
            raise XError(f"X returned HTTP {reply.status}.", reply.status,
                         max(_seconds(headers.get("x-rate-limit-reset")), _http_date(retry)), _seconds(retry))
        try:
            if len(reply.body) > MAX_BODY:
                raise ValueError
            data = json.loads(reply.body, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
            if not isinstance(data, dict) or data.get("errors", []) != []:
                raise ValueError
            meta = data.get("meta", {})
            if not isinstance(meta, dict) or any(
                part.get(flag, False) is not False for part in (data, meta) for flag in ("partial", "truncated")
            ):
                raise ValueError
        except (ValueError, TypeError, RecursionError):
            raise XError("X returned an incomplete or ambiguous response.") from None
        return data

    def identity(self, expected):
        user_id(expected)
        data = self._request("GET", "/2/users/me").get("data")
        if not isinstance(data, dict) or data.get("id") != expected:
            raise LiveError("Authenticated user ID does not match the expected owner.")

    def page(self, owner, kind, size, cursor=None, *, rich=None):
        if kind not in ("followers", "following", "blocking") or type(size) is not int or not 1 <= size <= 1000:
            raise LiveError("Invalid X list or page size.")
        expand_profiles = (kind == "followers") if rich is None else bool(rich)
        if expand_profiles and kind not in ("followers", "following"):
            raise LiveError("Profile expansion is only supported for followers and following.")
        params = {"max_results": size}
        if expand_profiles:
            params["user.fields"] = FOLLOWER_FIELDS if kind == "followers" else FOLLOWING_FIELDS
            params["expansions"] = FOLLOWER_EXPANSIONS
            params["post.fields"] = POST_FIELDS
        if cursor is not None:
            params["pagination_token"] = cursor
        body = self._request("GET", f"/2/users/{user_id(owner)}/{kind}?" + urlencode(params))
        meta = body.get("meta")
        rows = body.get("data", [])
        if (not isinstance(meta, dict) or not isinstance(rows, list)
                or type(meta.get("result_count")) is not int or meta["result_count"] != len(rows)
                or len(rows) > size
                or any(part.get(key, owner) != owner for part in (meta, body)
                       for key in ("owner_id", "source_user_id"))):
            raise XError("Incomplete X list page.")
        next_token = meta.get("next_token")
        if "next_token" in meta and (not isinstance(next_token, str) or not 1 <= len(next_token) <= 4096):
            raise XError("Invalid X continuation.")
        post_times = included_post_times(body) if expand_profiles else {}
        observed = []
        for row in rows:
            if not isinstance(row, dict):
                raise XError("Invalid X user on list page.")
            try:
                uid = user_id(row.get("id"))
            except LiveError:
                raise XError("Invalid X user on list page.") from None
            facts = {"id": uid}
            if expand_profiles:
                handle = row.get("username")
                if handle is not None and (not isinstance(handle, str) or not handle.isprintable() or len(handle) > 256):
                    raise XError("Invalid X username on list page.")
                facts["username"] = handle
                for key in ("verified", "protected"):
                    value = row.get(key)
                    if value is not None and type(value) is not bool:
                        raise XError("Invalid X safeguard on list page.")
                    facts[key] = value
                if "verified_type" in row and row["verified_type"] is not None:
                    vtype = row["verified_type"]
                    if not isinstance(vtype, str) or vtype not in VERIFIED_TYPES:
                        raise XError("Invalid X verified_type on list page.")
                    facts["verified_type"] = vtype
                facts.update(profile_facts(row))
                if "connection_status" in row:
                    status = row["connection_status"]
                    if not isinstance(status, list) or not all(v in CONNECTION_STATUS for v in status):
                        raise XError("Invalid X connection status on list page.")
                    facts["connection_status"] = status
                post_id = facts.get("most_recent_post_id")
                if post_id in post_times:
                    facts["last_post_at"] = post_times[post_id]
            observed.append(facts)
        return observed, next_token

    def following_page(self, owner, size=1000, cursor=None):
        """Fetch one enriched page of accounts the owner follows."""
        return self.page(owner, "following", size, cursor, rich=True)

    def unfollow(self, owner, target):
        """Unfollow target via DELETE /2/users/{owner}/following/{target}."""
        owner = user_id(owner)
        target = user_id(target)
        result = self._request("DELETE", f"/2/users/{owner}/following/{target}")
        data = result.get("data")
        if (not isinstance(data, dict) or data.get("following") is not False
                or data.get("target_user_id", target) != target
                or data.get("source_user_id", owner) != owner):
            raise XError("X unfollow acknowledgement was ambiguous.")

    def change(self, owner, target, *, block):
        path = f"/2/users/{user_id(owner)}/blocking"
        target = user_id(target)
        result = (self._request("POST", path, {"target_user_id": target}) if block
                  else self._request("DELETE", path + "/" + target))
        data = result.get("data")
        if (not isinstance(data, dict) or data.get("blocking") is not block
                or data.get("target_user_id", target) != target or data.get("source_user_id", owner) != owner):
            raise XError("X write acknowledgement was ambiguous.")
