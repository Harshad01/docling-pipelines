# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""
Core job management aggregation primitives.

This package owns batch/node aggregation behavior for the
hexagonal job statistics architecture.
"""

from .aggregator import MetadataAggregator
from .batch_aggregator import aggregate_batch_node_stats, apply_kg_progress_to_record
from .strategies import AggregationStrategy

__all__ = [
    "AggregationStrategy",
    "MetadataAggregator",
    "aggregate_batch_node_stats",
    "apply_kg_progress_to_record",
]
