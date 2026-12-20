"""One-shot Smart Shake state machine regressions."""

import pytest

from custom_components.philips_homeid.hd9285_smart_shake import SmartShake


def report(status="setting", remaining=120, drawer=False, **overrides):
    data = {
        "connected": True,
        "productState": "active",
        "shadow_power_on": True,
        "productError": 0,
        "hd9285_session_at": 1.0,
        "hd9285_ncp_ready": True,
        "hd9285_ncp_status": status,
        "airfryer": {
            "time": 120,
            "cur_time": remaining,
            "drawer_open": drawer,
            "error": 0,
            "preset": 0,
        },
    }
    data.update(overrides)
    return data


def prepare():
    shake = SmartShake()
    assert shake.arm(report(), True)
    assert shake.observe(report("cooking"), True, 1) is None
    assert shake.observe(report("cooking", 61), True, 60) is None
    assert shake.observe(report("cooking", 60), True, 61) == "pause"
    return shake


def test_shake_requires_complete_drawer_cycle():
    shake = prepare()
    assert shake.observe(report("pause", 60), True, 62) is None
    shake.paused(62)
    assert shake.observe(report("pause", 60), True, 63) is None
    assert shake.observe(report("pause", 60, True), True, 64) is None
    assert shake.phase == "wait_close"
    assert shake.observe(report("pause", 60), True, 65) == "resume"
    assert shake.observe(report("pause", 60), True, 66) is None
    shake.observe(report("cooking", 59), True, 67)
    assert not shake.enabled
    assert shake.observe(report("cooking", 30), True, 80) is None


def test_native_resume_does_not_send_second_start():
    shake = prepare()
    shake.paused(62)
    shake.observe(report("pause", 60, True), True, 63)
    assert shake.observe(report("cooking", 60), True, 64) is None
    assert not shake.enabled


@pytest.mark.parametrize(
    "reason",
    [
        "disconnect",
        "session",
        "error",
        "native",
        "timeout",
        "stop",
        "unknown_drawer",
        "changed_time",
    ],
)
def test_abort_pending_resume(reason):
    shake = prepare()
    shake.paused(62)
    shake.observe(report("pause", 60, True), True, 63)
    props, now = report("pause", 60), 64
    if reason == "disconnect":
        props["connected"] = False
    elif reason == "session":
        props["hd9285_session_at"] = 2.0
    elif reason == "error":
        props["airfryer"]["error"] = 1
    elif reason == "native":
        props["airfryer"]["shake"] = True
    elif reason == "timeout":
        now = 400
    elif reason == "stop":
        props["hd9285_ncp_status"] = "standby"
    elif reason == "unknown_drawer":
        props["airfryer"]["drawer_open"] = None
    elif reason == "changed_time":
        props["airfryer"]["time"] = 180
    assert shake.observe(props, True, now) is None
    assert not shake.enabled


def test_only_manual_and_custom_program_before_start():
    shake = SmartShake()
    props = report()
    props["airfryer"]["preset"] = 1
    assert not shake.arm(props, True)
    assert not shake.arm(report("cooking"), True)
    assert shake.arm(report(), True)
    shake.observe(report("cooking", 0), True, 1)
    assert shake.phase == "armed"
    shake.observe(report("cooking", 120), True, 2)
    assert shake.phase == "tracking"


def test_manual_pause_before_midpoint_cancels():
    shake = SmartShake()
    shake.arm(report(), True)
    shake.observe(report("cooking", 120), True, 1)
    assert shake.observe(report("pause", 80), True, 40) is None
    assert not shake.enabled


def test_drawer_open_before_pause_command_cancels():
    shake = prepare()
    shake.observe(report("pause", 60, True), True, 62)
    assert not shake.enabled
    assert shake.last_result == "drawer_open_before_pause"


def test_open_during_pause_confirmation_waits_for_close():
    shake = prepare()
    shake.pause_sent_at = 61
    props = report("pause", 60, True, hd9285_status_at=62, hd9285_full_status_at=62)
    assert shake.observe(props, True, 62) is None
    assert shake.phase == "pausing"
    assert shake.paused(63, True) is None
    assert shake.phase == "wait_close"
    assert shake.observe(report("pause", 60), True, 64) == "resume"


def test_verified_open_and_close_during_pause_confirmation_is_not_lost():
    shake = prepare()
    shake.pause_sent_at = 61
    shake.observe(
        report("pause", 60, True, hd9285_status_at=62, hd9285_full_status_at=62),
        True,
        62,
    )
    shake.observe(report("pause", 60), True, 63)
    assert shake.paused(64) == "resume"
    assert shake.phase == "resuming"


def test_unverified_open_close_during_pause_confirmation_does_not_resume():
    shake = prepare()
    shake.pause_sent_at = 61
    shake.observe(report("pause", 60, True), True, 62)
    shake.observe(report("pause", 60), True, 63)
    assert shake.paused(64) is None
    assert shake.phase == "wait_open"
