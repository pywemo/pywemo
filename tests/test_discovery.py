"""Tests for the pywemo.discovery module."""

from __future__ import annotations

from socket import gaierror
from typing import Any
from unittest import mock

import pytest
from hypothesis import given
from hypothesis import strategies as st

from pywemo import discovery, exceptions, ssdp
from pywemo.ouimeaux_device.api.service import (
    _ResolvedDescriptions,
)
from pywemo.ouimeaux_device.api.xsd_types import (
    ActionProperties,
    DeviceDescription,
    ServiceDescription,
    ServiceProperties,
)

TEST_LOCATION = "http://192.168.1.100:49153/setup.xml"


@pytest.fixture(autouse=True)
def _clear_seen_udns():
    discovery._udn_seen.clear()
    yield
    discovery._udn_seen.clear()


def _service_pair(
    name: str, action_names: list[str]
) -> tuple[ServiceProperties, ServiceDescription]:
    props = ServiceProperties(
        service_type=f"urn:Belkin:service:{name}:1",
        service_id=f"urn:Belkin:serviceId:{name}1",
        description_url=f"/{name}scpd.xml",
        control_url=f"/upnp/control/{name}1",
        event_subscription_url=f"/upnp/event/{name}1",
    )
    desc = ServiceDescription(
        actions=[
            ActionProperties(name=action_name, arguments=[])
            for action_name in action_names
        ]
    )
    return props, desc


def _make_descriptions(
    udn: str,
    services: list[tuple[ServiceProperties, ServiceDescription]] | None = None,
) -> _ResolvedDescriptions:
    if services is None:
        services = [
            _service_pair(
                "basicevent",
                [
                    "GetBinaryState",
                    "SetBinaryState",
                    "GetCrockpotState",
                    "SetCrockpotState",
                    "GetMacAddr",
                ],
            ),
            _service_pair("deviceevent", ["GetAttributes", "SetAttributes"]),
            _service_pair("insight", ["GetInsightParams"]),
            _service_pair("rules", ["FetchRules", "StoreRules"]),
            _service_pair(
                "bridge",
                ["GetEndDevices", "GetDeviceStatus", "SetDeviceStatus"],
            ),
        ]
    device_desc = DeviceDescription(
        firmware_version="WeMo_WW_2.00.2769.PVT",
        name="Test Device",
        mac="001122334455",
        manufacturer="Belkin International Inc.",
        model="Socket",
        model_name="Socket",
        serial_number="SERIALNUMBER",
        udn=udn,
        _config_any={},
        _device_type="urn:Belkin:device:controllee:1",
        _services=[props for props, _ in services],
    )
    return _ResolvedDescriptions(device=device_desc, services=services)


@pytest.mark.parametrize(
    "udn,wemo_class,required_services",
    [
        (
            "uuid:Socket-1_0-SERIALNUMBER",
            discovery.Switch,
            [("basicevent", ["GetBinaryState", "SetBinaryState"])],
        ),
        (
            "uuid:Lightswitch-1_0-SERIALNUMBER",
            discovery.LightSwitchLongPress,
            [
                ("basicevent", ["GetBinaryState", "SetBinaryState"]),
                ("rules", ["FetchRules", "StoreRules"]),
            ],
        ),
        (
            "uuid:Lightswitch-2_0-SERIALNUMBER",
            discovery.LightSwitchLongPress,
            [
                ("basicevent", ["GetBinaryState", "SetBinaryState"]),
                ("rules", ["FetchRules", "StoreRules"]),
            ],
        ),
        (
            "uuid:Lightswitch-3_0-SERIALNUMBER",
            discovery.LightSwitchLongPress,
            [
                ("basicevent", ["GetBinaryState", "SetBinaryState"]),
                ("rules", ["FetchRules", "StoreRules"]),
            ],
        ),
        (
            "uuid:Lightswitch-9_0-SERIALNUMBER",
            discovery.LightSwitch,
            [("basicevent", ["GetBinaryState", "SetBinaryState"])],
        ),
        (
            "uuid:Dimmer-1_0-SERIALNUMBER",
            discovery.DimmerLongPress,
            [
                ("basicevent", ["GetBinaryState", "SetBinaryState"]),
                ("rules", ["FetchRules", "StoreRules"]),
            ],
        ),
        (
            "uuid:Dimmer-2_0-SERIALNUMBER",
            discovery.DimmerV2,
            [("basicevent", ["GetBinaryState", "SetBinaryState"])],
        ),
        (
            "uuid:Dimmer-9_0-SERIALNUMBER",
            discovery.Dimmer,
            [("basicevent", ["GetBinaryState", "SetBinaryState"])],
        ),
        (
            "uuid:Insight-1_0-SERIALNUMBER",
            discovery.Insight,
            [
                ("basicevent", ["GetBinaryState", "SetBinaryState"]),
                ("insight", ["GetInsightParams"]),
            ],
        ),
        (
            "uuid:Sensor-1_0-SERIALNUMBER",
            discovery.Motion,
            [("basicevent", ["GetBinaryState"])],
        ),
        (
            "uuid:Maker-1_0-SERIALNUMBER",
            discovery.Maker,
            [
                ("basicevent", ["GetBinaryState", "SetBinaryState"]),
                ("deviceevent", ["GetAttributes", "SetAttributes"]),
            ],
        ),
        (
            "uuid:Bridge-1_0-SERIALNUMBER",
            discovery.Bridge,
            [
                ("basicevent", ["GetBinaryState", "GetMacAddr"]),
                (
                    "bridge",
                    ["GetEndDevices", "GetDeviceStatus", "SetDeviceStatus"],
                ),
            ],
        ),
        (
            "uuid:CoffeeMaker-1_0-SERIALNUMBER",
            discovery.CoffeeMaker,
            [
                ("basicevent", ["GetBinaryState", "SetBinaryState"]),
                ("deviceevent", ["GetAttributes", "SetAttributes"]),
            ],
        ),
        (
            "uuid:Crockpot-1_0-SERIALNUMBER",
            discovery.CrockPot,
            [
                (
                    "basicevent",
                    [
                        "GetBinaryState",
                        "GetCrockpotState",
                        "SetCrockpotState",
                        "SetBinaryState",
                    ],
                ),
            ],
        ),
        (
            "uuid:Humidifier-1_0-SERIALNUMBER",
            discovery.Humidifier,
            [
                ("basicevent", ["GetBinaryState", "SetBinaryState"]),
                ("deviceevent", ["GetAttributes", "SetAttributes"]),
            ],
        ),
        (
            "uuid:OutdoorPlug-1_0-SERIALNUMBER",
            discovery.OutdoorPlug,
            [("basicevent", ["GetBinaryState", "SetBinaryState"])],
        ),
        (
            "uuid:Heater-1_0-SERIALNUMBER",
            discovery.Heater,
            [
                ("basicevent", ["GetBinaryState", "SetBinaryState"]),
                ("deviceevent", ["GetAttributes", "SetAttributes"]),
            ],
        ),
    ],
)
def test_discover_devices(udn, wemo_class, required_services):
    mock_entry = mock.create_autospec(ssdp.UPNPEntry, instance=True)
    mock_entry.udn = udn
    mock_entry.location = TEST_LOCATION
    service_pairs = [
        _service_pair(svc_name, actions)
        for svc_name, actions in required_services
    ]
    descriptions = _make_descriptions(udn, services=service_pairs)

    with (
        mock.patch("pywemo.discovery.ssdp") as mock_ssdp,
        mock.patch.object(
            discovery._ResolvedDescriptions,
            "from_setup_url",
            return_value=descriptions,
        ),
        mock.patch.object(
            wemo_class, "__init__", return_value=None
        ) as mock_init,
    ):
        mock_ssdp.scan.return_value = [mock_entry]
        devices = discovery.discover_devices()

    mock_init.assert_called_once_with(
        TEST_LOCATION, _descriptions=descriptions
    )
    assert len(devices) == 1
    assert isinstance(devices[0], wemo_class)


def test_discover_devices_empty():
    mock_entry = mock.create_autospec(ssdp.UPNPEntry, instance=True)
    mock_entry.udn = "no matches"
    mock_entry.location = TEST_LOCATION
    descriptions = _make_descriptions("no matches")

    with (
        mock.patch("pywemo.discovery.ssdp") as mock_ssdp,
        mock.patch.object(
            discovery._ResolvedDescriptions,
            "from_setup_url",
            return_value=descriptions,
        ),
    ):
        mock_ssdp.scan.return_value = [mock_entry]
        devices = discovery.discover_devices()

    assert devices == []


def test_device_from_description(vcr):
    with vcr.use_cassette("WeMo_US_2.00.2769.PVT.yaml"):
        switch = discovery.device_from_description(
            "http://192.168.1.100:49153/setup.xml"
        )
    assert isinstance(switch, discovery.Switch)


@pytest.mark.parametrize(
    "exc",
    [exceptions.HTTPException, exceptions.InvalidSchemaError],
)
def test_device_from_description_returns_none(exc):
    with mock.patch.object(
        discovery._ResolvedDescriptions,
        "from_setup_url",
        side_effect=exc("failure"),
    ):
        assert (
            discovery.device_from_description("http://127.0.0.1/setup.xml")
            is None
        )


def test_device_from_uuid_and_location_returns_none():
    assert discovery.device_from_uuid_and_location("", "") is None
    assert (
        discovery.device_from_uuid_and_location(
            "", "http://127.0.0.1/setup.xml"
        )
        is None
    )
    assert (
        discovery.device_from_uuid_and_location(
            "uuid:Socket-1_0-SERIALNUMBER", ""
        )
        is None
    )

    for exc in (exceptions.HTTPException, exceptions.InvalidSchemaError):
        with mock.patch.object(
            discovery._ResolvedDescriptions,
            "from_setup_url",
            side_effect=exc("failure"),
        ):
            assert (
                discovery.device_from_uuid_and_location(
                    "uuid:Socket-1_0-SERIALNUMBER",
                    "http://127.0.0.1/setup.xml",
                )
                is None
            )

    descriptions = _make_descriptions("uuid:Unsupported-1_0-SERIALNUMBER")
    with (
        mock.patch.object(
            discovery._ResolvedDescriptions,
            "from_setup_url",
            return_value=descriptions,
        ),
        mock.patch(
            "pywemo.discovery.UnsupportedDevice",
            side_effect=exceptions.PyWeMoException("setup failed"),
        ),
    ):
        assert (
            discovery.device_from_uuid_and_location(
                "uuid:Unsupported-1_0-SERIALNUMBER",
                "http://127.0.0.1/setup.xml",
                debug=True,
            )
            is None
        )


def test_device_from_uuid_and_location_returns_unsupported():
    unsupported = mock.create_autospec(
        discovery.UnsupportedDevice, instance=True
    )
    descriptions = _make_descriptions("uuid:Unsupported-1_0-SERIALNUMBER")
    with (
        mock.patch.object(
            discovery._ResolvedDescriptions,
            "from_setup_url",
            return_value=descriptions,
        ),
        mock.patch(
            "pywemo.discovery.UnsupportedDevice", return_value=unsupported
        ),
    ):
        assert (
            discovery.device_from_uuid_and_location(
                "uuid:Unsupported-1_0-SERIALNUMBER",
                "http://127.0.0.1/setup.xml",
                debug=True,
            )
            == unsupported
        )


def test_create_device_missing_service_falls_back_and_logs():
    udn = "uuid:Lightswitch-1_0-SERIALNUMBER"
    url = "http://127.0.0.1/setup.xml"
    descriptions = _make_descriptions(udn)

    with (
        mock.patch.object(
            discovery.LightSwitchLongPress,
            "_check_required_services",
            side_effect=exceptions.MissingServiceError("longpress"),
        ),
        mock.patch.object(discovery.LightSwitch, "_check_required_services"),
        mock.patch.object(
            discovery.LightSwitch, "__init__", return_value=None
        ) as mock_init,
    ):
        result = discovery._create_device(url, descriptions, debug=False)
        assert isinstance(result, discovery.LightSwitch)
        mock_init.assert_called_once_with(url, _descriptions=descriptions)


def test_call_once_per_udn():
    call_count = 0

    def increment_call_count():
        nonlocal call_count
        call_count += 1

    def decrement_call_count():
        nonlocal call_count
        call_count -= 1

    for udn in ("a_udn", "b_udn"):
        discovery._call_once_per_udn(udn, increment_call_count)
        assert call_count == 1

        discovery._call_once_per_udn(udn, decrement_call_count)
        assert call_count == 0

        discovery._call_once_per_udn(udn, increment_call_count)
        assert call_count == 0

        discovery._call_once_per_udn(udn, decrement_call_count)
        assert call_count == 0


@given(
    host=st.one_of(st.ip_addresses(), st.text()),
    port=st.one_of(st.none(), st.integers()),
    raises=st.booleans(),
)
def test_setup_url_for_address(
    host: str, port: int | None, raises: bool
) -> None:
    kwargs = {}
    if raises:
        kwargs["side_effect"] = gaierror
    else:
        kwargs["return_value"] = "127.0.0.1"
    with (
        mock.patch.object(discovery, "gethostbyname", **kwargs),
        mock.patch.object(discovery, "probe_wemo", return_value=port),
    ):
        url = discovery.setup_url_for_address(host=host, port=port)
    if port:
        assert url.endswith(f":{port}/setup.xml")


def test_initial_request_session_uses_initial_then_default_settings():
    url = "http://192.168.1.100:49153/setup.xml"
    scpd_url = "http://192.168.1.100:49153/basicevent.xml"
    session = discovery._InitialRequestSession(url)
    recorded_calls: list[dict[str, Any]] = []

    def _fake_request(
        method: str,
        req_url: str,
        retries: int | object = None,
        timeout: float | None = None,
        **kwargs: Any,
    ):
        recorded_calls.append(
            {
                "method": method,
                "url": req_url,
                "retries": retries,
                "timeout": timeout,
                "kwargs": kwargs,
            }
        )
        resp = mock.MagicMock()
        resp.status = 200
        resp.data = b""
        resp.content = b""
        return resp

    with mock.patch.object(
        discovery.Session, "request", side_effect=_fake_request
    ):
        session.get(url, headers={"X-Test": "1"})
        session.get(scpd_url)

    assert len(recorded_calls) == 2

    first = recorded_calls[0]
    assert first["method"] == "GET"
    assert first["url"] == url
    assert first["retries"] == 0
    assert first["timeout"] == discovery.REQUESTS_TIMEOUT
    assert first["kwargs"] == {"headers": {"X-Test": "1"}}

    second = recorded_calls[1]
    assert second["method"] == "GET"
    assert second["url"] == scpd_url
    assert second["retries"] is None
    assert second["timeout"] is None
    assert second["kwargs"] == {}
