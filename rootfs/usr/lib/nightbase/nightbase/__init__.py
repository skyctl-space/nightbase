# SPDX-License-Identifier: MIT
"""Nightbase's own tools: power ports, first-boot seed, data partition, hotspot.

Every path goes through nightbase.common.path_of() so the tests can run against
a fake root (NIGHTBASE_ROOT), and every external command goes through a
Runner so the tests can record them instead of running them.
"""
