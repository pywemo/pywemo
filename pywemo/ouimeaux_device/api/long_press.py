"""Methods to make changes to the long press rules for a device.

Wemo devices store a database of rules that configure actions for the device. A
long press rule is activated when the button on the device is pressed for 2
seconds. A person can press the button for 2 seconds and, based on the rules
configured for the device, it will turn on/off/toggle other Wemo devices on the
network. The methods in this mixin allow editing of the devices that are
controlled by a long press.

A device whose clock is unset has been observed to ignore its rules, long press
rules included, without reporting an error. Without the Belkin cloud nothing
sets the clock any more, and such a device can report a date in January 2000.
ensure_long_press_virtual_device therefore also sets the device clock with
schedule.sync_time.

To deliver a long press to pywemo, the device must also be able to find the
pywemo virtual device: it searches for it with SSDP multicast (UDP port 1900),
which the ssdp.DiscoveryResponder answers, and then sends the press to the
subscribe.SubscriptionRegistry HTTP server.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from enum import Enum
from typing import no_type_check

from ...exceptions import PyWeMoException
from .rules_db import RuleDevicesRow, RulesDb, RulesRow, rules_db_from_device
from .schedule import sync_time
from .service import RequiredService, RequiredServicesMixin

LOG = logging.getLogger(__name__)

# RulesRow.Type values.
RULE_TYPE_LONG_PRESS = "Long Press"

VIRTUAL_DEVICE_UDN = "uuid:Socket-1_0-PyWemoVirtualDevice"


class ActionType(Enum):
    """Action to perform when a long press rule is triggered."""

    TOGGLE = 2.0
    ON = 1.0
    OFF = 0.0


@no_type_check
def ensure_long_press_rule_exists(
    rules_db: RulesDb, device_name: str, device_udn: str
) -> RulesRow:
    """Ensure that a long press rule exists and is enabled for the device.

    Returns the long press rule.
    """
    current_rules = rules_db.rules_for_device(rule_type=RULE_TYPE_LONG_PRESS)
    for rule, _ in current_rules:
        if rule.State != "1":
            LOG.info("Enabling long press rule for device %s", device_name)
            rule.State = "1"
            rule.update_db(rules_db.cursor())
        return rule

    LOG.info("Adding long press rule for device %s", device_name)
    rule_orders = (
        r.RuleOrder for r in rules_db.rules.values() if r.RuleOrder is not None
    )
    new_rule = RulesRow(
        Name=f"{device_name} Long Press Rule",
        Type=RULE_TYPE_LONG_PRESS,
        RuleOrder=max(rule_orders, default=-1) + 1,
        StartDate="12201982",
        EndDate="07301982",
        State="1",
        Sync="NOSYNC",
    )
    rules_db.add_rule(new_rule)
    rules_db.add_rule_devices(
        RuleDevicesRow(
            RuleID=new_rule.RuleID,  # pylint: disable=no-member
            DeviceID=device_udn,
            GroupID=0,
            DayID=-1,
            StartTime=60,
            RuleDuration=86340,
            StartAction=ActionType.TOGGLE.value,
            EndAction=-1.0,
            SensorDuration=-1,
            Type=-1,
            Value=-1,
            Level=-1,
            ZBCapabilityStart="",
            ZBCapabilityEnd="",
            OnModeOffset=-1,
            OffModeOffset=-1,
            CountdownTime=-1,
            EndTime=86400,
        )
    )
    return new_rule


class LongPressMixin(RequiredServicesMixin):
    """Methods to make changes to the long press rules for a device."""

    EVENT_TYPE_LONG_PRESS = "LongPress"

    @classmethod
    def _required_services(cls) -> list[RequiredService]:
        return super()._required_services() + [
            RequiredService(name="rules", actions=["FetchRules", "StoreRules"])
        ]

    @no_type_check
    def list_long_press_udns(self) -> frozenset[str]:
        """Return a list of device UDNs that are configured for long press."""
        devices = []
        with rules_db_from_device(self) as rules_db:
            for rule, _ in rules_db.rules_for_device(
                rule_type=RULE_TYPE_LONG_PRESS
            ):
                devices.extend(rules_db.get_target_devices_for_rule(rule))
        return frozenset(devices)

    @no_type_check
    def add_long_press_udns(self, device_udns: Iterable[str]) -> None:
        """Add a list of device UDNs to be configured for long press."""
        with rules_db_from_device(self) as rules_db:
            rule = ensure_long_press_rule_exists(rules_db, self.name, self.udn)
            for udn in device_udns:
                if not udn:
                    continue
                if udn not in rules_db.get_target_devices_for_rule(rule):
                    rules_db.add_target_device_to_rule(rule, udn)

    @no_type_check
    def remove_long_press_udns(self, device_udns: Iterable[str]) -> None:
        """Remove a list of device UDNs from the long press configuration."""
        with rules_db_from_device(self) as rules_db:
            for rule, _ in rules_db.rules_for_device(
                rule_type=RULE_TYPE_LONG_PRESS
            ):
                for udn in device_udns:
                    if udn in rules_db.get_target_devices_for_rule(rule):
                        rules_db.remove_target_device_from_rule(rule, udn)

    @no_type_check
    def get_long_press_action(self) -> ActionType | None:
        """Fetch the ActionType for the long press rule.

        Will return None if no long press rule is configured for the device.
        """
        with rules_db_from_device(self) as rules_db:
            for _, device in rules_db.rules_for_device(
                rule_type=RULE_TYPE_LONG_PRESS
            ):
                return ActionType(device.StartAction)
        return None

    @no_type_check
    def set_long_press_action(self, action: ActionType) -> None:
        """Set the ActionType for the long press rule."""
        with rules_db_from_device(self) as rules_db:
            ensure_long_press_rule_exists(rules_db, self.name, self.udn)
            for _, device in rules_db.rules_for_device(
                rule_type=RULE_TYPE_LONG_PRESS
            ):
                device.StartAction = action.value

    def ensure_long_press_virtual_device(self) -> None:
        """Configure the device to notify pywemo when a long-press happens.

        The ensure_long_press_virtual_device method ensures that the pywemo
        virtual device is configured in the rules database for when a long
        press rule is triggered.

        It also sets the device clock, because a device whose clock is unset
        ignores its rules. A failure to set the clock is logged and does not
        prevent the rule from being configured.
        """
        self.add_long_press_udns([VIRTUAL_DEVICE_UDN])
        self._sync_time_for_rules()

    @no_type_check
    def _sync_time_for_rules(self) -> None:
        """Set the device clock so that the device runs its rules."""
        if "timesync" not in getattr(self, "services", {}):
            return
        try:
            sync_time(self)
        except PyWeMoException as err:
            LOG.warning(
                "Could not set the clock of %s; its long press rule will not "
                "run until the clock is set: %s",
                self.name,
                err,
            )

    def remove_long_press_virtual_device(self) -> None:
        """Remove the pywemo virtual device from the long press."""
        self.remove_long_press_udns([VIRTUAL_DEVICE_UDN])
