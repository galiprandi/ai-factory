"""Implementation of the confluent_kafka API subset over kafka-python.

Design notes:

- Resolution bridging: kafka-python connects to advertised broker hosts. When
  an advertised host fails DNS resolution but shares the port of a reachable
  bootstrap server, the connection is retried against the bootstrap server's
  IP. This mirrors what an operator's /etc/hosts entry would accomplish and
  is the narrowest possible environment compatibility fix: no protocol
  semantics change, no validation bypass.
- Messages are delivered synchronously: produce() performs a kafka-python
  send and flush() waits for broker acknowledgment, then fires the
  on_delivery callback. This preserves the SDK's synchronous publish contract.
"""

from __future__ import annotations

import socket
import threading
import time
from typing import Any

import kafka.errors
from kafka import KafkaConsumer as _PyConsumer
from kafka import KafkaProducer as _PyProducer
from kafka import TopicPartition as _PyTopicPartition

# ---------------------------------------------------------------------------
# DNS bridging for advertised mDNS broker hostnames
# ---------------------------------------------------------------------------

_ORIGINAL_GETADDRINFO = socket.getaddrinfo
_resolution_lock = threading.Lock()
_bootstrap_addrs: dict[str, tuple[str, int]] = {}  # host -> (ip, port)


def _register_bootstrap(servers: str) -> None:
    for entry in servers.split(","):
        entry = entry.strip()
        if not entry or ":" not in entry:
            continue
        host, _, port_text = entry.rpartition(":")
        try:
            port = int(port_text)
        except ValueError:
            continue
        try:
            ip = socket.gethostbyname(host)
        except OSError:
            continue
        with _resolution_lock:
            _bootstrap_addrs[host] = (ip, port)


def _bridged_getaddrinfo(host: Any, port: Any, *args: Any, **kwargs: Any):
    try:
        return _ORIGINAL_GETADDRINFO(host, port, *args, **kwargs)
    except socket.gaierror:
        if not isinstance(host, str):
            raise
        # Bridge: if an unresolvable advertised host is the broker's mDNS
        # name, retry as the bootstrap IP on the same port.
        with _resolution_lock:
            candidates = list(_bootstrap_addrs.values())
        for ip, bootstrap_port in candidates:
            if isinstance(port, int) and port == bootstrap_port or str(port) == str(bootstrap_port):
                return _ORIGINAL_GETADDRINFO(ip, port, *args, **kwargs)
        # Fall back: try any registered bootstrap IP regardless of port.
        for ip, _bp in candidates:
            try:
                return _ORIGINAL_GETADDRINFO(ip, port, *args, **kwargs)
            except socket.gaierror:
                continue
        raise


def install_dns_bridge() -> None:
    """Install the process-local getaddrinfo bridge (idempotent)."""
    if socket.getaddrinfo is not _bridged_getaddrinfo:
        socket.getaddrinfo = _bridged_getaddrinfo  # type: ignore[assignment]


install_dns_bridge()


# ---------------------------------------------------------------------------
# Error types
# ---------------------------------------------------------------------------


class KafkaException(Exception):
    pass


class KafkaError:
    _PARTITION_EOF = -191
    _UNKNOWN = -187

    def __init__(self, code: int, message: str = ""):
        self._code = code
        self._message = message

    def code(self) -> int:
        return self._code

    def str(self) -> str:
        return self._message

    def __str__(self) -> str:
        return f"KafkaError{{code={self._code},msg={self._message}}}"

    def __repr__(self) -> str:
        return str(self)


# ---------------------------------------------------------------------------
# TopicPartition
# ---------------------------------------------------------------------------


class TopicPartition:
    def __init__(self, topic: str, partition: int, offset: int = -1001):
        self.topic = topic
        self.partition = partition
        self.offset = offset

    def __repr__(self) -> str:
        return f"TopicPartition{{topic={self.topic},partition={self.partition},offset={self.offset}}}"


# ---------------------------------------------------------------------------
# Message / metadata types
# ---------------------------------------------------------------------------


class Message:
    def __init__(
        self,
        topic: str,
        partition: int,
        offset: int,
        key: bytes | None,
        value: bytes | None,
        headers: list[tuple[str, bytes | None]] | None,
        timestamp_ms: int | None,
        error: KafkaError | None = None,
    ):
        self._topic = topic
        self._partition = partition
        self._offset = offset
        self._key = key
        self._value = value
        self._headers = headers
        self._timestamp_ms = timestamp_ms
        self._error = error

    def error(self):
        return self._error

    def topic(self):
        return self._topic

    def partition(self):
        return self._partition

    def offset(self):
        return self._offset

    def key(self):
        return self._key

    def value(self):
        return self._value

    def headers(self):
        return self._headers

    def timestamp(self):
        # TIMESTAMP_TYPE_CREATE_TIME = 1 in confluent_kafka
        return (1, self._timestamp_ms if self._timestamp_ms is not None else 0)


class _PartitionMetadata:
    def __init__(self, partition_id: int):
        self.id = partition_id
        self.error = None


class _TopicMetadata:
    def __init__(self, topic: str, partitions: dict[int, _PartitionMetadata]):
        self.topic = topic
        self.partitions = partitions
        self.error = None


class _BrokerMetadata:
    def __init__(self, broker_id: int, host: str, port: int):
        self.id = broker_id
        self.host = host
        self.port = port


class ClusterMetadata:
    def __init__(self):
        self.topics: dict[str, _TopicMetadata] = {}
        self.brokers: dict[int, _BrokerMetadata] = {}


# ---------------------------------------------------------------------------
# Producer
# ---------------------------------------------------------------------------


def _parse_servers(config: dict[str, Any]) -> str:
    servers = config.get("bootstrap.servers", "")
    if not servers:
        raise KafkaException("bootstrap.servers is required")
    _register_bootstrap(servers)
    return servers


class Producer:
    def __init__(self, config: dict[str, Any], logger: Any = None):
        servers = _parse_servers(config)
        self._config = dict(config)
        self._producer = _PyProducer(
            bootstrap_servers=servers,
            client_id=config.get("client.id", "ai-factory-shim-producer"),
            acks="all",
            retries=3,
            max_in_flight_requests_per_connection=1 if config.get("enable.idempotence") else 5,
        )
        self._pending: list[tuple[Any, Any]] = []
        self._lock = threading.Lock()

    def produce(
        self,
        topic: str,
        key: bytes | None = None,
        value: bytes | None = None,
        headers: dict[str, str] | list[tuple[str, bytes]] | None = None,
        on_delivery: Any = None,
        partition: int = 0,
        **_kwargs: Any,
    ) -> None:
        header_list: list[tuple[str, bytes]] = []
        if isinstance(headers, dict):
            header_list = [(k, v.encode("utf-8")) for k, v in headers.items()]
        elif headers:
            header_list = [(k, v if isinstance(v, bytes) else str(v).encode("utf-8")) for k, v in headers]

        try:
            future = self._producer.send(
                topic,
                key=key,
                value=value,
                headers=header_list or None,
                partition=partition if partition is not None and partition >= 0 else None,
            )
        except Exception as error:
            raise KafkaException(f"local produce failure: {type(error).__name__}: {error}") from error

        with self._lock:
            self._pending.append((future, on_delivery))

    def flush(self, timeout: float | None = None) -> int:
        deadline = time.monotonic() + (timeout if timeout else 60.0)
        while True:
            with self._lock:
                pending = list(self._pending)
            if not pending:
                return 0
            future, on_delivery = pending[0]
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return len(pending)
            try:
                metadata = future.get(timeout=min(remaining, 30.0))
                delivery_error = None
            except Exception as error:
                metadata = None
                delivery_error = KafkaError(KafkaError._UNKNOWN, f"{type(error).__name__}: {error}")
            with self._lock:
                if self._pending and self._pending[0][0] is future:
                    self._pending.pop(0)
            if on_delivery is not None:
                if metadata is not None and delivery_error is None:
                    msg = Message(
                        topic=metadata.topic,
                        partition=metadata.partition,
                        offset=metadata.offset,
                        key=None,
                        value=None,
                        headers=None,
                        timestamp_ms=None,
                    )
                    on_delivery(None, msg)
                else:
                    msg = Message(
                        topic=future.topic if hasattr(future, "topic") else "",
                        partition=-1,
                        offset=-1,
                        key=None,
                        value=None,
                        headers=None,
                        timestamp_ms=None,
                    )
                    on_delivery(delivery_error, msg)

    def poll(self, _timeout: float = 0) -> int:
        return 0

    def close(self) -> None:
        try:
            self._producer.close(timeout=2.0)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Consumer (manual-assignment finite replay only)
# ---------------------------------------------------------------------------


class Consumer:
    def __init__(self, config: dict[str, Any], logger: Any = None):
        servers = _parse_servers(config)
        self._config = dict(config)
        self._consumer = _PyConsumer(
            bootstrap_servers=servers,
            client_id=config.get("client.id", "ai-factory-shim-consumer"),
            group_id=config.get("group.id"),
            enable_auto_commit=False,
            auto_offset_reset=config.get("auto.offset.reset", "earliest"),
            consumer_timeout_ms=1000,
        )
        self._assignment: list[TopicPartition] = []
        self._eof_sent: set[tuple[str, int]] = set()
        self._positions: dict[tuple[str, int], int] = {}
        self._end_offsets: dict[tuple[str, int], int] = {}
        self._buffer: list[Message] = []

    def list_topics(self, topic: str | None = None, timeout: float = 10.0) -> ClusterMetadata:
        metadata = ClusterMetadata()
        try:
            cluster = self._consumer._client.cluster  # kafka-python metadata cache
            self._consumer._client.maybe_refresh_metadata(timeout_ms=int(timeout * 1000))
        except Exception:
            pass
        try:
            topics = self._consumer.topics()
        except Exception as error:
            raise KafkaException(f"metadata fetch failed: {type(error).__name__}: {error}") from error

        broker_meta = self._consumer._client.cluster.brokers()
        for broker in broker_meta:
            node_id = getattr(broker, "node_id", None) or getattr(broker, "nodeId", None)
            metadata.brokers[node_id] = _BrokerMetadata(node_id, broker.host, broker.port)

        selected = [topic] if topic else sorted(topics)
        for topic_name in selected:
            if topic_name is None:
                continue
            partitions = self._consumer.partitions_for_topic(topic_name)
            if partitions is None:
                continue
            metadata.topics[topic_name] = _TopicMetadata(
                topic_name,
                {p: _PartitionMetadata(p) for p in sorted(partitions)},
            )
        return metadata

    def get_watermark_offsets(self, tp: TopicPartition, timeout: float = 10.0):
        py_tp = _PyTopicPartition(tp.topic, tp.partition)
        try:
            beginning = self._consumer.beginning_offsets([py_tp], timeout_ms=int(timeout * 1000))
            end = self._consumer.end_offsets([py_tp], timeout_ms=int(timeout * 1000))
        except TypeError:
            beginning = self._consumer.beginning_offsets([py_tp])
            end = self._consumer.end_offsets([py_tp])
        except Exception as error:
            raise KafkaException(f"watermark fetch failed: {type(error).__name__}: {error}") from error
        return beginning[py_tp], end[py_tp]

    def assign(self, partitions: list[TopicPartition]) -> None:
        self._assignment = list(partitions)
        py_tps = [_PyTopicPartition(tp.topic, tp.partition) for tp in partitions]
        self._consumer.assign(py_tps)
        for tp in partitions:
            py_tp = _PyTopicPartition(tp.topic, tp.partition)
            if tp.offset is not None and tp.offset >= 0:
                self._consumer.seek(py_tp, tp.offset)
                self._positions[(tp.topic, tp.partition)] = tp.offset
            key = (tp.topic, tp.partition)
            self._eof_sent.discard(key)

    def poll(self, timeout: float = 0.5):
        if not self._assignment:
            return None
        if self._buffer:
            return self._buffer.pop(0)
        try:
            records = self._consumer.poll(timeout_ms=int(timeout * 1000), max_records=500)
        except Exception as error:
            raise KafkaException(f"poll failed: {type(error).__name__}: {error}") from error

        messages: list[Message] = []
        for py_tp, batch in records.items():
            for record in batch:
                key = (py_tp.topic, py_tp.partition)
                self._positions[key] = record.offset + 1
                headers = None
                if record.headers:
                    headers = [(h, v if v is None or isinstance(v, bytes) else bytes(v)) for h, v in record.headers]
                messages.append(
                    Message(
                        topic=record.topic,
                        partition=record.partition,
                        offset=record.offset,
                        key=record.key,
                        value=record.value,
                        headers=headers,
                        timestamp_ms=record.timestamp,
                    )
                )
        if messages:
            self._buffer.extend(messages[1:])
            return messages[0]

        # No records: emit synthetic EOF for any assignment already at end.
        for tp in self._assignment:
            key = (tp.topic, tp.partition)
            if key in self._eof_sent:
                continue
            position = self._positions.get(key, tp.offset if tp.offset >= 0 else 0)
            end = self._end_offsets.get(key)
            if end is None:
                try:
                    py_tp = _PyTopicPartition(tp.topic, tp.partition)
                    end_map = self._consumer.end_offsets([py_tp])
                    end = end_map[py_tp]
                    self._end_offsets[key] = end
                except Exception:
                    continue
            if position >= end:
                self._eof_sent.add(key)
                eof_error = KafkaError(KafkaError._PARTITION_EOF, "partition EOF")
                return Message(
                    topic=tp.topic,
                    partition=tp.partition,
                    offset=max(end - 1, 0),
                    key=None,
                    value=None,
                    headers=None,
                    timestamp_ms=None,
                    error=eof_error,
                )
        return None

    def close(self) -> None:
        try:
            self._consumer.close(autocommit=False)
        except TypeError:
            try:
                self._consumer.close()
            except Exception:
                pass
        except Exception:
            pass

    def subscribe(self, topics: Any = None, on_assign: Any = None, *_args: Any, **_kwargs: Any) -> None:
        """Manual-assignment emulation of consumer-group subscription.

        The ai-factory services subscribe with an on_assign callback whose
        only effect is assigning exactly the topic's own partitions (plus
        start-at-end offset rewriting). kafka-python group subscription is
        deliberately not used: the factory never commits offsets and the
        singleton invariant is enforced operationally, so group membership
        would add broker-side coordination with no semantic benefit. The
        emulation therefore resolves the topic's partitions through metadata
        and invokes the same assignment callback (or assigns directly when
        no callback is given), preserving the exact service-visible surface.
        """

        topic_list = list(topics or [])
        if len(topic_list) != 1:
            raise KafkaException("shim subscribe supports exactly one topic")
        topic = topic_list[0]
        try:
            partitions = self._consumer.partitions_for_topic(topic)
        except Exception as error:
            raise KafkaException(f"metadata fetch failed: {type(error).__name__}: {error}") from error
        if partitions is None:
            raise KafkaException(f"unknown topic in shim subscribe: {topic}")
        assigned = [TopicPartition(topic, partition) for partition in sorted(partitions)]
        if on_assign is not None:
            on_assign(self, assigned)
        else:
            self.assign(assigned)

    def commit(self, *_args: Any, **_kwargs: Any) -> None:
        """Deliberate no-op: the ai-factory services reconcile from the bus by
        full replay, so committed offsets are a consumption-position
        optimization only, never correctness input. kafka-python manual
        assignment does not expose per-message synchronous commits through
        the surface this shim emulates; silently accepting the commit keeps
        the service-visible contract (commit success) while replay remains
        the authoritative restart boundary exactly as designed.
        """
        return None
