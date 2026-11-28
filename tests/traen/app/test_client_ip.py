"""Telemetry reads the caller's address from the edge proxy's own header (m002, TEST-014).

The header set is the one Scaleway's container edge sent on 2026-10-03 (TASK-001's
capture), with documentation addresses in place of the real ones: one
``x-envoy-external-address`` value, an ``x-forwarded-for`` chain, and an internal socket
peer. A caller can prepend to ``x-forwarded-for``, so it must never win.
"""

from __future__ import annotations

import pytest

from traen.app.telemetry import _client_ip

SCALEWAY_HEADERS = [
    (b"host", b"app.example.functions.fnc.fr-par.scw.cloud"),
    (b"forwarded", b'for="[2001:db8::7]";proto=https, for=198.51.100.20'),
    (b"x-envoy-external-address", b"2001:db8::7"),
    (b"x-forwarded-for", b"203.0.113.66, 2001:db8::7, 198.51.100.20, 198.51.100.21"),  # first hop spoofed
    (b"x-forwarded-proto", b"https"),
    (b"x-request-id", b"2ac495e5-5f75-46af-8b3a-14bcb1ea12c4"),
]
INTERNAL_PEER = ("10.0.0.12", 41234)


def test_scaleway_edge_address_wins_over_a_spoofed_forwarded_for():
    assert _client_ip({"headers": SCALEWAY_HEADERS, "client": INTERNAL_PEER}) == "2001:db8::7"


@pytest.mark.parametrize(
    "header", [b"x-forwarded-for", b"x-real-ip", b"true-client-ip", b"cf-connecting-ip", b"forwarded"]
)
def test_without_an_edge_header_the_socket_peer_is_used(header):
    """A client can send any header it likes, so only the edge's own counts."""
    scope = {"headers": [(header, b"203.0.113.66")], "client": INTERNAL_PEER}
    assert _client_ip(scope) == "10.0.0.12"


def test_no_header_and_no_peer_is_none():
    assert _client_ip({"headers": []}) is None
