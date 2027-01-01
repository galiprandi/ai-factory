"""Pure-Python API-compatible subset of confluent_kafka over kafka-python.

Implements exactly the surface the ai-factory codebase uses:

- Producer: produce(...) with headers + on_delivery callback, flush(timeout)
- Consumer: manual assignment only — assign(list[TopicPartition]), poll(t),
  list_topics(topic, timeout), get_watermark_offsets(tp, timeout), close()
- TopicPartition, KafkaError (with _PARTITION_EOF), KafkaException

Not a general replacement; only the ai-factory usage patterns are supported.
"""

from .shim import (
    Consumer,
    KafkaError,
    KafkaException,
    Producer,
    TopicPartition,
)

__version__ = "2.16.2-shim"

__all__ = [
    "Consumer",
    "KafkaError",
    "KafkaException",
    "Producer",
    "TopicPartition",
]
