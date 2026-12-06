"""Module to discover WeMo devices."""

from __future__ import annotations

import logging
from ipaddress import ip_address
from socket import gaierror, gethostbyname
from typing import Any, Callable

import urllib3

from . import ssdp
from .exceptions import (
    HTTPException,
    InvalidSchemaError,
    MissingServiceError,
    PyWeMoException,
)
from .ouimeaux_device import Device, UnsupportedDevice, probe_wemo
from .ouimeaux_device.api.service import (
    REQUESTS_TIMEOUT,
    Session,
    _ResolvedDescriptions,
)
from .ouimeaux_device.bridge import Bridge
from .ouimeaux_device.coffeemaker import CoffeeMaker
from .ouimeaux_device.crockpot import CrockPot
from .ouimeaux_device.dimmer import Dimmer, DimmerLongPress, DimmerV2
from .ouimeaux_device.heater import Heater
from .ouimeaux_device.humidifier import Humidifier
from .ouimeaux_device.insight import Insight
from .ouimeaux_device.lightswitch import LightSwitch, LightSwitchLongPress
from .ouimeaux_device.maker import Maker
from .ouimeaux_device.motion import Motion
from .ouimeaux_device.outdoor_plug import OutdoorPlug
from .ouimeaux_device.switch import Switch

LOG = logging.getLogger(__name__)

# Classes to attempt for each UDN prefix. The first matching UDN prefix is
# chosen, then each device class is checked until one is found with all
# required services. That class is then instantiated. See _create_device.
_udn_prefix_to_classes: tuple[tuple[str, tuple[type[Device], ...]], ...] = (
    ("uuid:Socket", (Switch,)),
    ("uuid:Lightswitch", (LightSwitchLongPress, LightSwitch)),
    ("uuid:Dimmer-2_0", (DimmerV2,)),
    ("uuid:Dimmer", (DimmerLongPress, Dimmer)),
    ("uuid:Insight", (Insight,)),
    ("uuid:Sensor", (Motion,)),
    ("uuid:Maker", (Maker,)),
    ("uuid:Bridge", (Bridge,)),
    ("uuid:CoffeeMaker", (CoffeeMaker,)),
    ("uuid:Crockpot", (CrockPot,)),
    ("uuid:Humidifier", (Humidifier,)),
    ("uuid:OutdoorPlug", (OutdoorPlug,)),
    ("uuid:Heater", (Heater,)),
)

# see _call_once_per_udn for use of _udn_seen
_udn_seen: set[tuple[str, Callable[..., Any]]] = set()


def _call_once_per_udn(
    udn: str, method: Callable[..., Any], *args: Any, **kwargs: Any
) -> None:
    key = (udn, method)
    if key in _udn_seen:
        return
    _udn_seen.add(key)
    method(*args, *kwargs)


def discover_devices(*, debug: bool = False, **kwargs: Any) -> list[Device]:
    """Find WeMo devices on the local network."""
    devices = (
        device_from_uuid_and_location(entry.udn, entry.location, debug=debug)
        for entry in ssdp.scan(**kwargs)
    )
    return [d for d in devices if d is not None]


class _InitialRequestSession(Session):
    """Session using REQUESTS_TIMEOUT and no retries for its first request."""

    def __init__(self, url: str) -> None:
        super().__init__(url)
        self._is_first_request = True

    def request(
        self,
        method: str,
        url: str,
        retries: int | urllib3.Retry | None = None,
        timeout: float | None = None,
        **kwargs: Any,
    ) -> urllib3.BaseHTTPResponse:
        if self._is_first_request:
            self._is_first_request = False
            return super().request(
                method, url, retries=0, timeout=REQUESTS_TIMEOUT, **kwargs
            )
        return super().request(
            method, url, retries=retries, timeout=timeout, **kwargs
        )


def _create_device(
    location: str,
    descriptions: _ResolvedDescriptions,
    debug: bool,
    *,
    udn: str | None = None,
) -> Device | None:
    udn = udn or descriptions.device.udn
    # Select the first matching UDN prefix.
    device_types = next(
        (
            device_types
            for prefix, device_types in _udn_prefix_to_classes
            if udn.startswith(prefix)
        ),
        (),
    )

    service_errors: list[MissingServiceError] = []
    for device_type in device_types:
        try:
            # pylint: disable=protected-access
            device_type._check_required_services(descriptions.services)
        except MissingServiceError as err:
            service_errors.append(err)
            # Fallback to the next device type if the services don't match.
            continue

        try:
            return device_type(location, _descriptions=descriptions)
        except PyWeMoException:
            _call_once_per_udn(
                udn,
                LOG.exception,
                "Device setup failed %s %s: %r",
                udn,
                location,
            )
            # Fall-through: Try UnsupportedDevice if debug is enabled.
            break
    else:
        msg = f"pyWeMo encountered a non-WeMo device {udn} {location}"
        _call_once_per_udn(
            udn,
            LOG.info,
            "%s",
            repr(ExceptionGroup(msg, service_errors))
            if service_errors
            else msg,
        )

    if udn.startswith("uuid:") and debug:
        # unsupported device, but if this function was called from
        # discover_devices then this should be a Belkin product and is probably
        # a WeMo product without a custom class yet.  So attempt to return a
        # basic object to allow manual interaction.
        try:
            device = UnsupportedDevice(location, _descriptions=descriptions)
        except PyWeMoException:
            LOG.exception("Device setup failed %s %s", udn, location)
        else:
            LOG.info(
                "Device with %s is not supported by pywemo, returning "
                "UnsupportedDevice object to allow manual interaction",
                udn,
            )
            return device

    return None


def device_from_description(
    description_url: str, *, debug: bool = False
) -> Device | None:
    """Return object representing WeMo device running at host, else None."""
    session = _InitialRequestSession(description_url)
    try:
        descriptions = _ResolvedDescriptions.from_setup_url(
            description_url, session=session
        )
    except HTTPException:
        LOG.exception("Failed to fetch description %s", description_url)
        return None
    except InvalidSchemaError:
        LOG.exception("Failed to parse description %s", description_url)
        return None

    return _create_device(description_url, descriptions, debug)


def device_from_uuid_and_location(
    uuid: str | None,
    location: str | None,
    *,
    debug: bool = False,
) -> Device | None:
    """Determine device class based on the device uuid."""
    if not (uuid and location):
        return None
    session = _InitialRequestSession(location)
    try:
        descriptions = _ResolvedDescriptions.from_setup_url(
            location, session=session
        )
    except HTTPException:
        _call_once_per_udn(
            uuid,
            LOG.exception,
            "Failed to fetch description %s %s",
            uuid,
            location,
        )
        return None
    except InvalidSchemaError as err:
        _call_once_per_udn(
            uuid,
            LOG.info,
            "pyWeMo encountered a non-WeMo device %s %s: %r",
            uuid,
            location,
            err,
        )
        return None

    return _create_device(location, descriptions, debug, udn=uuid)


def hostname_lookup(hostname: str) -> str:
    """Resolve a hostname into an IP address."""
    try:
        # The {host} must be resolved to an IP address; if this fails, this
        # will throw a socket.gaierror.
        host_address = gethostbyname(hostname)

        # Reset {host} to the resolved address.
        LOG.debug(
            "Resolved hostname %s to IP address %s.", hostname, host_address
        )
        return host_address

    except gaierror:
        # The {host}-as-hostname did not resolve to an IP address.
        LOG.debug("Could not resolve hostname %s to an IP address.", hostname)
        return hostname


def setup_url_for_address(host: str, port: int | None = None) -> str | None:
    """Determine setup.xml url for a given host and port pair."""
    # Force hostnames into IP addresses
    try:
        # Attempt to register {host} as an IP address; if this fails ({host} is
        # not an IP address), this will throw a ValueError.
        ip_address(host)
    except ValueError:
        # The provided {host} should be treated as a hostname.
        host = hostname_lookup(host)

    # Automatically determine the port if not provided.
    if not port:
        port = probe_wemo(host)

    if not port:
        return None

    return f"http://{host}:{port}/setup.xml"
