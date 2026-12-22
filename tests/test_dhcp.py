import pytest

from meshmgr import collector
from meshmgr.config import Settings
from meshmgr.parse import SAFE_OBJECTS, dhcp_in_use, dhcp_summary
from meshmgr.router import HB710, ReadOnlyViolation, _guard
from meshmgr.store import Store

POOL = [{"enable": "1", "X_TP_MainPool": "1", "minAddress": "10.0.0.2", "maxAddress": "10.0.0.249", "leaseTime": "7200"}]


def test_summary_of_the_main_pool():
    s = dhcp_summary([{"X_TP_MainPool": "0", "minAddress": "10.1.0.2", "maxAddress": "10.1.0.9"}] + POOL,
                     [{"enable": "1", "chaddr": "aa:bb:cc:dd:ee:ff", "yiaddr": "10.0.0.50"}])
    assert s == {"enabled": True, "first": "10.0.0.2", "last": "10.0.0.249", "size": 248, "lease_s": 7200,
                 "reserved": [{"mac": "AA:BB:CC:DD:EE:FF", "ip": "10.0.0.50", "enabled": True}]}
    assert dhcp_summary([], []) is None and dhcp_summary(None, None) is None


def test_in_use_counts_distinct_addresses_inside_the_range():
    s = dhcp_summary(POOL, [])
    assert dhcp_in_use(s, ["10.0.0.2", "10.0.0.2", "10.0.0.1", "10.0.0.250", None, "bad", "10.0.0.249"]) == 2
    assert dhcp_in_use(None, ["10.0.0.2"]) is None


def test_the_dhcp_objects_are_read_only():
    assert {"DEV2_DHCPV4_SERVER_POOL", "DEV2_DHCPV4_POOL_STATICADDR"} <= SAFE_OBJECTS
    act = HB710.__init__  # noqa: F841  (the guard is what matters)

    class Act:
        type, oid, stack, pstack, attrs = "so", "DEV2_DHCPV4_SERVER_POOL", "1,0,0,0,0,0", "0,0,0,0,0,0", ['"maxAddress":"10.0.0.9"']
    with pytest.raises(ReadOnlyViolation):
        _guard([Act()])


class FakeRouter:
    password = "x"

    def __init__(self, fail=False):
        self.fail, self.reads = fail, 0

    def read_dhcp(self):
        self.reads += 1
        if self.fail:
            raise ConnectionError("no answer")
        return POOL, []


def make(tmp_path, router):
    col = collector.Collector(Settings(db_path=tmp_path / "t.db"), Store(tmp_path / "t.db"))
    col.router = router
    return col


def test_read_every_half_hour_and_kept(tmp_path):
    col = make(tmp_path, FakeRouter())
    col._read_dhcp(1e9)
    col._read_dhcp(1e9 + collector.DHCP_EVERY_S - 1)
    assert col.router.reads == 1 and col.dhcp["size"] == 248 and col.dhcp["read"] == 1e9
    assert make(tmp_path, FakeRouter()).dhcp["first"] == "10.0.0.2"  # survives a restart
    col._read_dhcp(1e9 + collector.DHCP_EVERY_S)
    assert col.router.reads == 2


def test_a_failed_read_keeps_the_last_answer(tmp_path):
    col = make(tmp_path, FakeRouter())
    col._read_dhcp(1e9)
    col.router = FakeRouter(fail=True)
    col._read_dhcp(1e9 + collector.DHCP_EVERY_S)
    assert col.dhcp["size"] == 248
