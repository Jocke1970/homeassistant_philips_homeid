"""HD9285 power must not be inferred from NCP idle alone."""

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


def _ncp(client, status):
    client._handle_ncp_response(
        {
            "cn": "updatePort",
            "type": "event",
            "cid": "0",
            "status": 0,
            "data": {"portName": "Status", "properties": {"status": status}},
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
