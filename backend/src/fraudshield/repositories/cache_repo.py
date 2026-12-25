"""Distributed cache & reliable stream queue (In-Memory local fallback + Redis production)."""

from __future__ import annotations

from collections import defaultdict, deque
import json
import threading
import time
import uuid
from typing import Any, Protocol


class CacheRepository(Protocol):
    """Contract for idempotency, atomic velocity counters, and reliable audit streams."""

    def get_idempotent(self, key: str) -> str | None: ...
    def set_idempotent(self, key: str, value: str, ttl_seconds: int = 86_400) -> None: ...
    def increment_velocity(self, entity_key: str, window_seconds: int = 300) -> int: ...
    def enqueue_audit(self, payload: dict[str, Any]) -> str: ...
    def read_audit_batch(self, count: int = 20) -> list[tuple[str, dict[str, Any]]]: ...
    def ack_audit(self, msg_id: str) -> None: ...
    def push_dlq(self, msg_id: str, payload: dict[str, Any], error: str) -> None: ...
    def dlq_size(self) -> int: ...
    def read_dlq_batch(self, count: int = 50) -> list[tuple[str, dict[str, Any]]]: ...
    def remove_dlq_entry(self, msg_id: str) -> None: ...
    def check_rate_limit(self, client_key: str, max_per_minute: int) -> bool: ...
    def revoke_jti(self, jti: str, ttl_seconds: int) -> None: ...
    def is_jti_revoked(self, jti: str) -> bool: ...
    def publish_sync(self, topic: str, version_val: str) -> None: ...
    def track_entity_fanout(self, entity_key: str, account_id: str, window_seconds: int = 300) -> int: ...
    def publish_live_event(self, seq_id: int, event_id: str, event_type: str, payload: dict[str, Any]) -> None: ...
    def read_live_events(self, after_seq_id: int, count: int = 50) -> tuple[list[dict[str, Any]], bool]: ...


class InMemoryCacheRepository:
    """Thread-safe local fallback implementing TTL idempotency, sliding velocity, and queue+DLQ."""

    def __init__(self, default_ttl: int = 86_400, default_window: int = 300) -> None:
        self._lock = threading.Lock()
        self._default_ttl = default_ttl
        self._default_window = default_window
        self._idempotency: dict[str, tuple[str, float]] = {}
        self._velocity: dict[str, deque[float]] = defaultdict(deque)
        self._rate_hits: dict[str, deque[float]] = defaultdict(deque)
        self._revoked_jti: dict[str, float] = {}
        self._fanout: dict[str, dict[str, float]] = defaultdict(dict)
        self._live_events: deque[dict[str, Any]] = deque(maxlen=1000)
        self._stream: deque[tuple[str, dict[str, Any]]] = deque()
        self._dlq: list[dict[str, Any]] = []

    def get_idempotent(self, key: str) -> str | None:
        now = time.monotonic()
        with self._lock:
            entry = self._idempotency.get(key)
            if entry is None:
                return None
            val, expires_at = entry
            if now >= expires_at:
                del self._idempotency[key]
                return None
            return val

    def set_idempotent(self, key: str, value: str, ttl_seconds: int | None = None) -> None:
        ttl = ttl_seconds if ttl_seconds is not None else self._default_ttl
        with self._lock:
            self._idempotency[key] = (value, time.monotonic() + ttl)

    def increment_velocity(self, entity_key: str, window_seconds: int | None = None) -> int:
        win = window_seconds if window_seconds is not None else self._default_window
        now = time.monotonic()
        cutoff = now - win
        with self._lock:
            q = self._velocity[entity_key]
            while q and q[0] < cutoff:
                q.popleft()
            q.append(now)
            return len(q)

    def enqueue_audit(self, payload: dict[str, Any]) -> str:
        msg_id = str(uuid.uuid4())
        with self._lock:
            self._stream.append((msg_id, payload))
        return msg_id

    def read_audit_batch(self, count: int = 20) -> list[tuple[str, dict[str, Any]]]:
        batch: list[tuple[str, dict[str, Any]]] = []
        with self._lock:
            for _ in range(min(count, len(self._stream))):
                batch.append(self._stream.popleft())
        return batch

    def ack_audit(self, msg_id: str) -> None:
        # Popped on read in local queue; no-op
        _ = msg_id

    def push_dlq(self, msg_id: str, payload: dict[str, Any], error: str) -> None:
        with self._lock:
            self._dlq.append({"msg_id": msg_id, "payload": payload, "error": error})

    def dlq_size(self) -> int:
        with self._lock:
            return len(self._dlq)

    def read_dlq_batch(self, count: int = 50) -> list[tuple[str, dict[str, Any]]]:
        with self._lock:
            return [
                (entry["msg_id"], entry["payload"])
                for entry in self._dlq[:count]
            ]

    def remove_dlq_entry(self, msg_id: str) -> None:
        with self._lock:
            self._dlq = [e for e in self._dlq if e["msg_id"] != msg_id]

    def check_rate_limit(self, client_key: str, max_per_minute: int) -> bool:
        now = time.monotonic()
        cutoff = now - 60.0
        with self._lock:
            q = self._rate_hits[client_key]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= max_per_minute:
                return False
            q.append(now)
            return True

    def revoke_jti(self, jti: str, ttl_seconds: int) -> None:
        with self._lock:
            self._revoked_jti[jti] = time.monotonic() + ttl_seconds

    def is_jti_revoked(self, jti: str) -> bool:
        now = time.monotonic()
        with self._lock:
            exp = self._revoked_jti.get(jti)
            if exp is None:
                return False
            if now >= exp:
                del self._revoked_jti[jti]
                return False
            return True

    def publish_sync(self, topic: str, version_val: str) -> None:
        _ = (topic, version_val)

    def track_entity_fanout(self, entity_key: str, account_id: str, window_seconds: int | None = None) -> int:
        win = window_seconds if window_seconds is not None else self._default_window
        now = time.monotonic()
        cutoff = now - win
        with self._lock:
            members = self._fanout[entity_key]
            expired = [k for k, ts in members.items() if ts < cutoff]
            for k in expired:
                del members[k]
            members[account_id] = now
            return len(members)

    def publish_live_event(self, seq_id: int, event_id: str, event_type: str, payload: dict[str, Any]) -> None:
        with self._lock:
            self._live_events.append(
                {"seq_id": seq_id, "event_id": event_id, "event_type": event_type, "payload": payload}
            )

    def read_live_events(self, after_seq_id: int, count: int = 50) -> tuple[list[dict[str, Any]], bool]:
        with self._lock:
            if not self._live_events:
                return [], False
            oldest_seq = self._live_events[0]["seq_id"]
            if after_seq_id > 0 and after_seq_id < oldest_seq - 1:
                return [], True
            events = [e for e in self._live_events if e["seq_id"] > after_seq_id][:count]
            return events, False


# Atomic sliding-window velocity Lua script for Redis
_VELOCITY_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local member = ARGV[3]
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
redis.call('ZADD', key, now, member)
local count = redis.call('ZCARD', key)
redis.call('EXPIRE', key, window + 5)
return count
"""


# Atomic sliding-window rate-limiter Lua script for Redis
_RATE_LIMIT_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = 60.0
local limit = tonumber(ARGV[2])
local member = ARGV[3]
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
local current = redis.call('ZCARD', key)
if current >= limit then
    return 0
end
redis.call('ZADD', key, now, member)
redis.call('EXPIRE', key, 65)
return 1
"""


_FANOUT_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local member = ARGV[3]
local max_items = tonumber(ARGV[4])
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
redis.call('ZADD', key, now, member)
local card = redis.call('ZCARD', key)
if card > max_items then
    redis.call('ZREMRANGEBYRANK', key, 0, card - max_items - 1)
    card = max_items
end
redis.call('EXPIRE', key, window + 5)
return card
"""


class RedisCacheRepository:
    """Production Redis implementation using atomic Lua velocity, TTL keys, and Streams + DLQ."""

    STREAM_KEY = "stream:fraudshield:audit"
    DLQ_KEY = "stream:fraudshield:audit:dlq"
    LIVE_EVENTS_KEY = "stream:fraudshield:events"
    SYNC_CHANNEL = "fraudshield:sync"
    GROUP_NAME = "audit-workers"

    def __init__(
        self,
        redis_url: str,
        consumer_name: str = "worker-1",
        default_ttl: int = 86_400,
        default_window: int = 300,
    ) -> None:
        import redis

        self.client = redis.Redis.from_url(redis_url, decode_responses=True)
        self.consumer_name = consumer_name
        self._default_ttl = default_ttl
        self._default_window = default_window
        self._velocity_script = self.client.register_script(_VELOCITY_LUA)
        self._rate_limit_script = self.client.register_script(_RATE_LIMIT_LUA)
        self._fanout_script = self.client.register_script(_FANOUT_LUA)
        self._ensure_group()

    def _ensure_group(self) -> None:
        try:
            self.client.xgroup_create(self.STREAM_KEY, self.GROUP_NAME, id="0", mkstream=True)
        except Exception as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    def get_idempotent(self, key: str) -> str | None:
        val = self.client.get(f"idempotency:{key}")
        return str(val) if val is not None else None

    def set_idempotent(self, key: str, value: str, ttl_seconds: int | None = None) -> None:
        ttl = ttl_seconds if ttl_seconds is not None else self._default_ttl
        self.client.set(f"idempotency:{key}", value, nx=True, ex=ttl)

    def increment_velocity(self, entity_key: str, window_seconds: int | None = None) -> int:
        win = window_seconds if window_seconds is not None else self._default_window
        now = time.time()
        member = f"{now}:{uuid.uuid4().hex[:8]}"
        count = self._velocity_script(keys=[f"vel:{entity_key}"], args=[now, win, member])
        return int(count)

    def enqueue_audit(self, payload: dict[str, Any]) -> str:
        msg_id = self.client.xadd(self.STREAM_KEY, {"payload": json.dumps(payload)})
        return str(msg_id)

    def read_audit_batch(self, count: int = 20) -> list[tuple[str, dict[str, Any]]]:
        resp: Any = self.client.xreadgroup(
            self.GROUP_NAME,
            self.consumer_name,
            {self.STREAM_KEY: ">"},
            count=count,
            block=1000,
        )
        items: list[tuple[str, dict[str, Any]]] = []
        for _stream, messages in resp:
            for msg_id, fields in messages:
                items.append((str(msg_id), json.loads(fields["payload"])))
        return items

    def ack_audit(self, msg_id: str) -> None:
        self.client.xack(self.STREAM_KEY, self.GROUP_NAME, msg_id)

    def push_dlq(self, msg_id: str, payload: dict[str, Any], error: str) -> None:
        self.client.xadd(
            self.DLQ_KEY,
            {"orig_id": msg_id, "payload": json.dumps(payload), "error": error},
        )
        self.ack_audit(msg_id)

    def dlq_size(self) -> int:
        res: Any = self.client.xlen(self.DLQ_KEY)
        return int(res)

    def read_dlq_batch(self, count: int = 50) -> list[tuple[str, dict[str, Any]]]:
        entries: Any = self.client.xrange(self.DLQ_KEY, min="-", max="+", count=count)
        items: list[tuple[str, dict[str, Any]]] = []
        for entry_id, fields in entries:
            raw_payload = fields.get("payload", "{}")
            try:
                parsed = json.loads(raw_payload)
            except Exception:
                parsed = {"_corrupt_raw": raw_payload}
            items.append((str(entry_id), parsed))
        return items

    def remove_dlq_entry(self, msg_id: str) -> None:
        self.client.xdel(self.DLQ_KEY, msg_id)

    def check_rate_limit(self, client_key: str, max_per_minute: int) -> bool:
        now = time.time()
        member = f"{now}:{uuid.uuid4().hex[:8]}"
        allowed = self._rate_limit_script(keys=[f"rl:{client_key}"], args=[now, max_per_minute, member])
        return bool(int(allowed))

    def revoke_jti(self, jti: str, ttl_seconds: int) -> None:
        self.client.set(f"revoked_jti:{jti}", "1", ex=max(1, ttl_seconds))

    def is_jti_revoked(self, jti: str) -> bool:
        return bool(self.client.exists(f"revoked_jti:{jti}"))

    def publish_sync(self, topic: str, version_val: str) -> None:
        self.client.publish(self.SYNC_CHANNEL, json.dumps({"topic": topic, "version": version_val}))

    def track_entity_fanout(self, entity_key: str, account_id: str, window_seconds: int | None = None) -> int:
        win = window_seconds if window_seconds is not None else self._default_window
        now = time.time()
        count: Any = self._fanout_script(
            keys=[f"fanout:{entity_key}"],
            args=[now, win, account_id, 1000],
        )
        return int(count)

    def publish_live_event(self, seq_id: int, event_id: str, event_type: str, payload: dict[str, Any]) -> None:
        self.client.xadd(
            self.LIVE_EVENTS_KEY,
            {
                "seq_id": str(seq_id),
                "event_id": event_id,
                "event_type": event_type,
                "payload": json.dumps(payload),
            },
            maxlen=5000,
            approximate=True,
        )

    def read_live_events(self, after_seq_id: int, count: int = 50) -> tuple[list[dict[str, Any]], bool]:
        # Read latest 500 entries from the tail so streams >500 items never stall
        entries: Any = self.client.xrevrange(self.LIVE_EVENTS_KEY, max="+", min="-", count=500)
        if not entries:
            return [], False
        parsed_all: list[dict[str, Any]] = []
        for _eid, fields in reversed(entries):
            parsed_all.append(
                {
                    "seq_id": int(fields["seq_id"]),
                    "event_id": fields["event_id"],
                    "event_type": fields["event_type"],
                    "payload": json.loads(fields["payload"]),
                }
            )
        oldest_seq = parsed_all[0]["seq_id"]
        if after_seq_id > 0 and after_seq_id < oldest_seq - 1:
            return [], True
        filtered = [e for e in parsed_all if e["seq_id"] > after_seq_id][:count]
        return filtered, False
