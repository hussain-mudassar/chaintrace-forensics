"""Wallets of one campaign must land in one group, also through a chain of shared addresses."""
from research.dev_groups import connected


def test_shared_addresses_join_wallets_through_a_chain():
    g = connected({"a": {"x"}, "b": {"x", "y"}, "c": {"y"}, "d": {"z"}, "e": set()})
    assert g["a"] == g["b"] == g["c"]
    assert len({g["a"], g["d"], g["e"]}) == 3


def test_a_wallet_that_is_anothers_collector_is_linked():
    g = connected({"a": {"b"}, "b": set(), "c": set()})
    assert g["a"] == g["b"] != g["c"]
