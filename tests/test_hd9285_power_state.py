"""HD9285 power must not be inferred from NCP idle alone."""

from types import SimpleNamespace

from custom_components.philips_homeid.binary_sensor import (
    PhilipsHomeIDConnectionSensor,
)
from custom_components.philips_homeid.mqtt_api import (
    FusionDeviceInfo,
    PhilipsMQTTClient,
)


def _client(model="HD9285"):
    return PhilipsMQTTClient(
        FusionDeviceInfo(
            thing_name="test",
            device_id="test",
            tenant="test",
            mqtt_host="example.invalid",
            platform_rest_url="https://example.invalid",
            model_name=model,
        )
    )


def _shadow(client, **reported):
    client._handle_shadow({"state": {"reported": reported}})


def _ncp(client, status, *, full=True):
    properties = {"status": status}
    if full:
        properties.update({"drw_opn": False, "error": 0, "temp": 180, "time": 60})
    client._handle_ncp_response(
        {
            "cn": "updatePort",
            "type": "event",
            "cid": "0",
            "status": 0,
            "data": {"portName": "Status", "properties": properties},
        }
    )


def _on(client):
    return client.device_state.power_on


def test_false_activated():
    client = _client()
    _shadow(client, connected=True, productState="standby", powerOn=False)
    _ncp(client, "idle")
    assert _on(client) is False
    _shadow(client, productState="idle", powerOn=True)
    assert _on(client) is True


def test_init_is_not_activation():
    client = _client()
    _shadow(client, connected=True, productState="init", powerOn=True)
    _ncp(client, "idle")
    assert _on(client) is False
    _shadow(client, productState="standby", powerOn=False)
    assert _on(client) is False


def test_cloud_first_needs_ncp():
    client = _client()
    _shadow(client, connected=True, productState="active", powerOn=True)
    assert _on(client) is False
    _ncp(client, "setting")
    assert _on(client) is True


def test_disconnect_invalidates_ncp():
    client = _client()
    _shadow(client, connected=True, productState="active", powerOn=True)
    _ncp(client, "setting")
    assert _on(client) is True
    _shadow(client, connected=False)
    assert _on(client) is False
    _ncp(client, "idle")
    _shadow(client, connected=True, productState="active", powerOn=True)
    assert _on(client) is False
    _ncp(client, "idle")
    assert _on(client) is True


def test_partial_report_keeps_raw_power():
    client = _client()
    _shadow(client, connected=True, productState="active", powerOn=True)
    _ncp(client, "setting")
    _shadow(client, productError="0")
    assert _on(client) is True
    _ncp(client, "standby")
    assert _on(client) is False


def test_other_models_keep_existing_semantics():
    client = _client("HD9280")
    _shadow(client, connected=True, productState="standby", powerOn=False)
    _ncp(client, "idle")
    assert _on(client) is True


def test_boot_drops_cached_drawer_and_settings():
    client = _client()
    _shadow(client, connected=True, productState="active", powerOn=True)
    _ncp(client, "setting")
    assert client.device_state.properties["airfryer"]["drawer_open"] is False
    _shadow(client, productState="init", powerOn=True)
    assert "airfryer" not in client.device_state.properties
    _ncp(client, "idle", full=False)
    assert "airfryer" not in client.device_state.properties
    _shadow(client, productState="active", powerOn=True)
    _ncp(client, "idle", full=False)
    assert _on(client) is False
    assert client.device_state.properties["hd9285_ncp_ready"] is False
    _ncp(client, "setting")
    assert _on(client) is True


def test_reconnect_partial_shadow_cannot_restore_old_power():
    client = _client()
    _shadow(client, connected=True, productState="active", powerOn=True)
    _ncp(client, "setting")
    _shadow(client, connected=False)
    assert "airfryer" not in client.device_state.properties
    _shadow(client, connected=True)
    _ncp(client, "idle")
    assert _on(client) is False


def test_delta_updates_after_full_status():
    client = _client()
    _shadow(client, connected=True, productState="active", powerOn=True)
    _ncp(client, "setting")
    _ncp(client, "idle", full=False)
    assert _on(client) is True
    _ncp(client, "standby", full=False)
    assert _on(client) is False


def _diagnostic(client, key):
    coordinator = SimpleNamespace(
        mqtt_client=client,
        device_id="test",
        device_info=client.device_state.device_info,
        device_state=client.device_state,
    )
    entity = PhilipsHomeIDConnectionSensor(coordinator, key)
    assert entity.available is True
    return entity.is_on


def test_diagnostics_distinguish_cloud_ncp_and_activation():
    client = _client()
    client._connected = True
    _shadow(client, connected=True, productState="standby", powerOn=False)
    assert _diagnostic(client, "mqtt_connected") is True
    assert _diagnostic(client, "cloud_connected") is True
    assert _diagnostic(client, "ncp_ready") is False
    _ncp(client, "standby")
    assert _diagnostic(client, "activation_ready") is True
    assert _diagnostic(client, "verified_active") is False
    _ncp(client, "idle", full=False)
    assert _diagnostic(client, "activation_ready") is False
    assert _diagnostic(client, "verified_active") is False
    _shadow(client, productState="idle", powerOn=True)
    assert _diagnostic(client, "verified_active") is True


def test_diagnostics_remain_visible_when_mqtt_is_offline():
    client = _client()
    _shadow(client, connected=True, productState="active", powerOn=True)
    _ncp(client, "setting")
    client._connected = False
    for key in (
        "mqtt_connected",
        "cloud_connected",
        "ncp_ready",
        "activation_ready",
        "verified_active",
    ):
        assert _diagnostic(client, key) is False
