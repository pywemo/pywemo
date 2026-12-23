"""Helper(s) for long press testing on supported devices."""

import contextlib
import logging
import os
import sqlite3
import tempfile
from unittest.mock import patch

import pytest

from pywemo.exceptions import ActionException
from pywemo.ouimeaux_device.api import long_press, rules_db

SYNC_TIME = "pywemo.ouimeaux_device.api.long_press.sync_time"


class TestLongPress:
    """Test methods that are shared between devices that support long press."""

    method = "pywemo.ouimeaux_device.api.long_press.rules_db_from_device"

    @pytest.fixture
    def rules_db_from_device(self, device):
        with tempfile.TemporaryDirectory(prefix="wemorules_") as temp_dir:
            rules_file_name = os.path.join(temp_dir, "rules.db")
            rules_db._create_empty_db(rules_file_name)
            try:
                conn = sqlite3.connect(rules_file_name)
                conn.row_factory = sqlite3.Row
                rdb = rules_db.RulesDb(conn, device.udn, device.name)

                @contextlib.contextmanager
                def yield_rdb(*_):
                    yield rdb

                with patch(TestLongPress.method, side_effect=yield_rdb):
                    yield rdb
            finally:
                conn.close()

    def test_supports_long_press(self, device):
        """Verify that the device has long press support."""
        assert device.supports_long_press()

    @pytest.mark.usefixtures("rules_db_from_device")
    def test_list_add_remove_long_press_udns(self, device):
        """Verify that devices can be added/removed for long press control."""
        udns = frozenset(["uuid:1", "uuid:2"])
        device.add_long_press_udns(udns)
        assert device.list_long_press_udns() == udns

        device.remove_long_press_udns(udns)
        assert device.list_long_press_udns() == frozenset()

    @pytest.mark.usefixtures("rules_db_from_device")
    def test_get_set_long_press_action(self, device):
        """Test code for getting the ActionType of a long press."""
        assert device.get_long_press_action() is None

        device.set_long_press_action(long_press.ActionType.OFF)
        assert device.get_long_press_action() == long_press.ActionType.OFF

    @pytest.mark.usefixtures("rules_db_from_device")
    def test_ensure_remove_long_press_virtual_device(self, device):
        """Test that the virtual device can be added and removed."""
        assert device.list_long_press_udns() == frozenset()

        with patch(SYNC_TIME, return_value=True) as sync_time:
            device.ensure_long_press_virtual_device()
        assert device.list_long_press_udns() == frozenset(
            [long_press.VIRTUAL_DEVICE_UDN]
        )
        # The device does not run any rule while its clock is unset.
        sync_time.assert_called_once_with(device)

        device.remove_long_press_virtual_device()
        assert device.list_long_press_udns() == frozenset()

    @pytest.mark.usefixtures("rules_db_from_device")
    def test_ensure_long_press_virtual_device_clock_failure(
        self, device, caplog
    ):
        """A failure to set the clock does not prevent the rule setup."""
        with (
            patch(SYNC_TIME, side_effect=ActionException("timeout")),
            caplog.at_level(logging.WARNING),
        ):
            device.ensure_long_press_virtual_device()
        assert device.list_long_press_udns() == frozenset(
            [long_press.VIRTUAL_DEVICE_UDN]
        )
        assert "Could not set the clock" in caplog.text

    @pytest.mark.usefixtures("rules_db_from_device")
    def test_ensure_long_press_virtual_device_without_timesync(self, device):
        """Devices without a timesync service only get the rule."""
        with (
            patch.dict(device.services),
            patch(SYNC_TIME) as sync_time,
        ):
            device.services.pop("timesync", None)
            device.ensure_long_press_virtual_device()
        assert device.list_long_press_udns() == frozenset(
            [long_press.VIRTUAL_DEVICE_UDN]
        )
        sync_time.assert_not_called()

    def test_required_services(self, device):
        assert (
            long_press.RequiredService(
                name="rules", actions=["FetchRules", "StoreRules"]
            )
            in device._required_services()
        )
