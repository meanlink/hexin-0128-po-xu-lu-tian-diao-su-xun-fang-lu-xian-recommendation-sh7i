"""Dispatch a domain command and persist its typed outcome and audit event."""
from hashlib import sha256
from importlib import import_module
import json
import sqlite3

from runtime import auth, storage
from runtime.errors import BusinessError


def operations():
    return import_module("domain.commands").OPERATIONS


def canonical(value):
    def convert(item):
        if isinstance(item, sqlite3.Row):
            return dict(item)
        raise TypeError(f"Non-JSON result {type(item).__name__}")
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=convert, allow_nan=False)


_DOMAIN_MODULE = None


def domain_module():
    global _DOMAIN_MODULE
    if _DOMAIN_MODULE is None:
        _DOMAIN_MODULE = import_module("domain.commands")
    return _DOMAIN_MODULE


def invoke(command, body, role, path=None, request_key=None):
    if not isinstance(body, dict):
        raise BusinessError("Command body must be an object", 400)
    if role not in auth.ROLES:
        raise BusinessError("Unknown service role", 403)
    domain = domain_module()
    record = domain.OPERATIONS.get(command)
    if record is None:
        raise BusinessError("Unknown command", 404)
    handler, roles = record
    if role not in roles:
        raise BusinessError("Role cannot perform this command", 403, code="forbidden")
    if request_key is not None and (not request_key.isascii() or not 1 <= len(request_key) <= 96):
        raise BusinessError("Invalid idempotency key", 400)
    # Authorization-sensitive reads must see the currently committed policy.
    if command in getattr(domain, "NO_REPLAY", ()):
        request_key = None
    read_only = getattr(domain, "is_read_only", lambda command: False)(command)
    checksum = None if read_only else sha256(canonical(body).encode()).hexdigest()
    with storage.transaction(path, write=not read_only) as conn:
        if request_key:
            old = conn.execute(
                "SELECT request_digest,result FROM service_replies WHERE operation=? AND role=? AND request_key=?",
                (command, role, request_key),
            ).fetchone()
            if old:
                if old["request_digest"] != checksum:
                    raise BusinessError("Idempotency key was used with a different body")
                return json.loads(old["result"])
        outcome = handler(conn, body, role)
        # 只序列化一次：同一份规范化 JSON 既作为返回对象也用于幂等留档。
        encoded = canonical(outcome)
        # 只读命令不改变状态，无需追加写审计事件（也为读路径省掉一次 INSERT 的延迟）。
        if not read_only:
            conn.execute("INSERT INTO service_events(operation,role) VALUES(?,?)", (command, role))
        if request_key:
            conn.execute(
                "INSERT INTO service_replies VALUES(?,?,?,?,?)",
                (command, role, request_key, checksum, encoded),
            )
        return json.loads(encoded)


def list_for(role):
    return sorted(name for name, (_, roles) in operations().items() if role in roles)
