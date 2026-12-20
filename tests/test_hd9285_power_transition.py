"""HD9285 power transitions must follow observed state, not inferred power."""

import asyncio
import time
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.philips_homeid.coordinator import PhilipsHomeIDCoordinator
from custom_components.philips_homeid.hd9285_auto_off import CompletionTracker


def _coordinator(status="standby", cloud_on=False):
    coordinator = PhilipsHomeIDCoordinator.__new__(PhilipsHomeIDCoordinator)
    coordinator._hd9285_power_lock = asyncio.Lock()
    coordinator._is_fusion = True
    coordinator.device_info = SimpleNamespace(model_name="HD9285")
    coordinator._ensure_fusion_control_port = AsyncMock(return_value=True)
    coordinator.mqtt_client = MagicMock(connected=True)
    coordinator.mqtt_client.has_cooking_control_port.return_value = True
    props = {
        "connected": True,
        "productState": "idle" if cloud_on else "standby",
        "productError": "0",
        "shadow_power_on": cloud_on,
        "hd9285_ncp_ready": True,
        "hd9285_session_at": 1.0,
        "hd9285_ncp_status": status,
        "airfryer": {
            "drawer_open": False,
            "error": 0,
            "preset": 0,
            "temp_unit": False,
        },
    }
    coordinator._state = SimpleNamespace(properties=props, power_on=cloud_on)

    async def read():
        now = time.monotonic()
        props["hd9285_full_status_at"] = now
        props["hd9285_status_at"] = now
        props["hd9285_shadow_at"] = now

    async def wait(session, predicate):
        observation = coordinator._hd9285_observation()
        return observation.get("hd9285_session_at") == session and predicate(
            observation
        )

    async def command(port, payload):
        status = payload["status"]
        props["hd9285_ncp_status"] = status
        props["hd9285_status_at"] = time.monotonic()
        # The real failure: idle is emitted, but the cloud stays in standby.
        if status != "idle":
            on = status == "setting"
            props["shadow_power_on"] = on
            props["productState"] = "active" if on else "standby"
            coordinator._state.power_on = on
        return True

    coordinator._hd9285_read = AsyncMock(side_effect=read)
    coordinator._hd9285_wait = AsyncMock(side_effect=wait)
    coordinator._mqtt_command = AsyncMock(side_effect=command)
    return coordinator, props


@pytest.mark.asyncio
async def test_wake_completes_false_idle_with_setting():
    coordinator, _ = _coordinator()
    assert await coordinator._async_hd9285_power(True)
    writes = [call.args[1] for call in coordinator._mqtt_command.await_args_list]
    assert writes == [
        {"status": "idle"},
        {"preset": 0, "temp_unit": False, "status": "setting"},
    ]


@pytest.mark.asyncio
async def test_existing_false_idle_is_not_toggled_to_standby():
    coordinator, _ = _coordinator(status="idle")
    assert await coordinator._async_hd9285_power(True)
    coordinator._mqtt_command.assert_awaited_once_with(
        "control", {"preset": 0, "temp_unit": False, "status": "setting"}
    )


@pytest.mark.asyncio
async def test_setting_without_cloud_confirmation_is_failure():
    coordinator, props = _coordinator()

    async def ncp_only(port, payload):
        props["hd9285_ncp_status"] = payload["status"]
        props["hd9285_status_at"] = time.monotonic()
        return True

    coordinator._mqtt_command.side_effect = ncp_only
    assert not await coordinator._async_hd9285_power(True)
    assert coordinator._mqtt_command.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["offline", "init", "drawer", "error", "preset"])
async def test_wake_blocks_unsafe_or_unknown_state(reason):
    coordinator, props = _coordinator()
    if reason == "offline":
        props["connected"] = False
    elif reason == "init":
        props["productState"] = "init"
    elif reason == "drawer":
        props["airfryer"]["drawer_open"] = True
    elif reason == "error":
        props["airfryer"]["error"] = 1
    else:
        props["airfryer"].pop("preset")
    assert not await coordinator._async_hd9285_power(True)
    coordinator._mqtt_command.assert_not_awaited()


@pytest.mark.asyncio
async def test_new_session_aborts_between_idle_and_setting():
    coordinator, props = _coordinator()

    async def lost_session(port, payload):
        props["hd9285_session_at"] = 2.0
        props["hd9285_ncp_status"] = "idle"
        return True

    coordinator._mqtt_command.side_effect = lost_session
    assert not await coordinator._async_hd9285_power(True)
    coordinator._mqtt_command.assert_awaited_once_with("control", {"status": "idle"})


@pytest.mark.asyncio
async def test_confirmed_standby_is_not_toggled():
    coordinator, _ = _coordinator()
    assert await coordinator._async_hd9285_power(False)
    coordinator._mqtt_command.assert_not_awaited()


@pytest.mark.asyncio
async def test_ambiguous_standby_does_not_send_toggle():
    coordinator, _ = _coordinator(status="idle")
    assert not await coordinator._async_hd9285_power(False)
    coordinator._mqtt_command.assert_not_awaited()


@pytest.mark.asyncio
async def test_power_off_requires_both_sources():
    coordinator, _ = _coordinator(status="idle", cloud_on=True)
    assert await coordinator._async_hd9285_power(False)
    coordinator._mqtt_command.assert_awaited_once_with("control", {"status": "standby"})


@pytest.mark.asyncio
async def test_false_off_is_not_retried():
    coordinator, _ = _coordinator(status="idle", cloud_on=True)
    coordinator._mqtt_command.side_effect = None
    coordinator._mqtt_command.return_value = True
    assert not await coordinator._async_hd9285_power(False)
    coordinator._mqtt_command.assert_awaited_once_with("control", {"status": "standby"})


@pytest.mark.asyncio
async def test_second_power_command_is_rejected_while_busy():
    coordinator, _ = _coordinator()
    async with coordinator._hd9285_power_lock:
        assert not await coordinator._async_hd9285_power(True)
    coordinator._mqtt_command.assert_not_awaited()


@pytest.mark.asyncio
async def test_false_activation_cannot_start_heating():
    coordinator, _ = _coordinator(status="idle")
    assert not await coordinator.async_airfryer_start()
    assert not await coordinator.async_airfryer_keep_warm()
    coordinator._mqtt_command.assert_not_awaited()


@pytest.mark.asyncio
async def test_verified_active_can_start_after_user_request():
    coordinator, _ = _coordinator(status="setting", cloud_on=True)
    assert await coordinator.async_airfryer_start()
    coordinator._mqtt_command.assert_awaited_once_with("control", {"status": "cooking"})


@pytest.mark.asyncio
async def test_start_is_blocked_during_power_transition():
    coordinator, _ = _coordinator(status="setting", cloud_on=True)
    async with coordinator._hd9285_power_lock:
        assert not await coordinator.async_airfryer_start()
    coordinator._mqtt_command.assert_not_awaited()


@pytest.mark.asyncio
async def test_stop_button_uses_verified_standby():
    coordinator, _ = _coordinator(status="idle", cloud_on=True)
    assert await coordinator.async_airfryer_stop()
    coordinator._mqtt_command.assert_awaited_once_with("control", {"status": "standby"})


def _auto_off_coordinator():
    coordinator, props = _coordinator()
    now = datetime.now(UTC)
    coordinator._hd9285_completion = CompletionTracker()
    coordinator._hd9285_completion.session = 1.0
    coordinator._hd9285_off_deadline = now
    coordinator._hd9285_off_handle = None
    coordinator._hd9285_off_generation = 1
    coordinator._hd9285_mains_since = now
    coordinator.config_entry = SimpleNamespace(
        options={
            "hd9285_auto_off": True,
            "hd9285_mains_switch": "switch.airfryer",
        }
    )
    coordinator.hass = MagicMock()
    coordinator.hass.states.get.return_value = SimpleNamespace(
        state="on", last_changed=now
    )
    coordinator.hass.services.async_call = AsyncMock()
    coordinator.async_update_listeners = MagicMock()
    props["airfryer"]["drawer_open"] = True
    return coordinator, props


@pytest.mark.asyncio
async def test_auto_off_verified_standby_with_open_drawer():
    coordinator, _ = _auto_off_coordinator()
    await coordinator._hd9285_auto_off(1)
    coordinator.hass.services.async_call.assert_awaited_once_with(
        "switch", "turn_off", {"entity_id": "switch.airfryer"}, blocking=True
    )
    assert coordinator.hd9285_off_deadline is None
    coordinator._mqtt_command.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["active", "session", "stale", "plug", "cancelled"])
async def test_auto_off_fails_closed(reason):
    coordinator, props = _auto_off_coordinator()
    if reason == "active":
        props["hd9285_ncp_status"] = "cooking"
        coordinator._state.power_on = True
    elif reason == "session":
        props["hd9285_session_at"] = 2.0
    elif reason == "stale":
        coordinator._hd9285_read = AsyncMock()
    elif reason == "plug":
        coordinator.hass.states.get.return_value.state = "off"
    else:
        coordinator._hd9285_cancel_auto_off()
    await coordinator._hd9285_auto_off(1)
    coordinator.hass.services.async_call.assert_not_awaited()
    coordinator._mqtt_command.assert_not_awaited()


@pytest.mark.asyncio
async def test_smart_shake_fresh_pause_and_drawer_resume():
    from custom_components.philips_homeid.hd9285_smart_shake import SmartShake

    coordinator, props = _coordinator(status="setting", cloud_on=True)
    coordinator._smart_shake = tracker = SmartShake()
    coordinator.async_update_listeners = MagicMock()
    props["airfryer"].update(time=120, cur_time=120)
    assert tracker.arm(props, True)
    props["hd9285_ncp_status"] = "cooking"
    tracker.observe(props, True, time.monotonic())
    props["airfryer"]["cur_time"] = 60
    assert tracker.observe(props, True, time.monotonic()) == "pause"

    async def command(port, payload, **kwargs):
        props["hd9285_ncp_status"] = payload["status"]
        return True

    coordinator._mqtt_command = AsyncMock(side_effect=command)
    await coordinator._async_smart_shake("pause", tracker.generation)
    assert tracker.phase == "wait_open"
    props["airfryer"]["drawer_open"] = True
    tracker.observe(props, True, time.monotonic())
    props["airfryer"]["drawer_open"] = False
    assert tracker.observe(props, True, time.monotonic()) == "resume"
    await coordinator._async_smart_shake("resume", tracker.generation)
    assert not tracker.enabled
    assert [c.args for c in coordinator._mqtt_command.await_args_list] == [
        ("control", {"status": "pause"}),
        ("control", {"status": "cooking"}),
    ]


@pytest.mark.asyncio
async def test_smart_shake_refuses_stale_pause():
    from custom_components.philips_homeid.hd9285_smart_shake import SmartShake

    coordinator, props = _coordinator(status="setting", cloud_on=True)
    coordinator._smart_shake = tracker = SmartShake()
    coordinator.async_update_listeners = MagicMock()
    props["airfryer"].update(time=120, cur_time=120)
    assert tracker.arm(props, True)
    props["hd9285_ncp_status"] = "cooking"
    tracker.observe(props, True, time.monotonic())
    props["airfryer"]["cur_time"] = 60
    assert tracker.observe(props, True, time.monotonic()) == "pause"
    coordinator._hd9285_wait = AsyncMock(return_value=False)
    await coordinator._async_smart_shake("pause", tracker.generation)
    coordinator._mqtt_command.assert_not_awaited()
    assert not tracker.enabled


@pytest.mark.asyncio
async def test_smart_shake_accepts_open_drawer_during_pause_confirmation():
    from custom_components.philips_homeid.hd9285_smart_shake import SmartShake

    coordinator, props = _coordinator(status="setting", cloud_on=True)
    coordinator._smart_shake = tracker = SmartShake()
    coordinator.async_update_listeners = MagicMock()
    props["airfryer"].update(time=120, cur_time=120)
    assert tracker.arm(props, True)
    props["hd9285_ncp_status"] = "cooking"
    tracker.observe(props, True, time.monotonic())
    props["airfryer"]["cur_time"] = 60
    assert tracker.observe(props, True, time.monotonic()) == "pause"

    async def command(port, payload, **kwargs):
        props["hd9285_ncp_status"] = payload["status"]
        if payload["status"] == "pause":
            props["airfryer"]["drawer_open"] = True
            tracker.observe(props, True, time.monotonic())
        return True

    coordinator._mqtt_command = AsyncMock(side_effect=command)
    await coordinator._async_smart_shake("pause", tracker.generation)
    assert tracker.phase == "wait_close"
    coordinator._mqtt_command.assert_awaited_once()
    props["airfryer"]["drawer_open"] = False
    assert tracker.observe(props, True, time.monotonic()) == "resume"
    await coordinator._async_smart_shake("resume", tracker.generation)
    assert tracker.last_result == "resume_sent"
