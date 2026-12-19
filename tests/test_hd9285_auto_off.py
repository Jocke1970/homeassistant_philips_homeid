"""Regression tests for the HD9285 completion and standby gates."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from custom_components.philips_homeid.hd9285_auto_off import (
    CompletionTracker,
    same_mains_session,
    verified_standby,
)


def report(status="standby", *, on=False, session=1.0, drawer=True, remaining=0):
    return {
        "connected": True,
        "productState": "active" if on else "standby",
        "shadow_power_on": on,
        "hd9285_session_at": session,
        "hd9285_ncp_ready": True,
        "hd9285_ncp_status": status,
        "airfryer": {"drawer_open": drawer, "cur_time": remaining},
    }


@pytest.mark.parametrize("drawer", [True, False, None])
def test_standby_independent_of_drawer(drawer):
    assert verified_standby(report(drawer=drawer), False)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("connected", False),
        ("productState", "init"),
        ("shadow_power_on", True),
        ("hd9285_ncp_ready", False),
        ("hd9285_ncp_status", "idle"),
    ],
)
def test_ambiguous_standby_rejected(key, value):
    props = report()
    props[key] = value
    assert not verified_standby(props, False)


def test_completes_once_and_retains_open_drawer_standby():
    tracker = CompletionTracker()
    assert tracker.observe(report(), False) == "cancel"
    assert tracker.observe(report("cooking", on=True), True) == "cancel"
    assert tracker.observe(report("finish", on=True), True) == "arm"
    assert tracker.observe(report(), False) == "hold"
    assert tracker.observe(report(), False) == "hold"
    assert tracker.observe(report("setting", on=True), True) == "cancel"


def test_direct_completion_with_zero_remaining():
    tracker = CompletionTracker()
    tracker.observe(report("cooking", on=True), True)
    tracker.observe(report("cooking"), False)
    assert tracker.observe(report(), False) == "arm"


def test_stop_with_remaining_does_not_arm():
    tracker = CompletionTracker()
    tracker.observe(report("cooking", on=True), True)
    assert tracker.observe(report(remaining=30), False) != "arm"


def test_reconnect_never_arms_from_old_cook():
    tracker = CompletionTracker()
    tracker.observe(report("cooking", on=True), True)
    assert tracker.observe(report(session=2.0), False) == "cancel"


def test_new_program_cancels_pending_shutdown():
    tracker = CompletionTracker()
    tracker.observe(report("cooking", on=True), True)
    tracker.observe(report("finish", on=True), True)
    assert tracker.observe(report("maintain", on=True), True) == "cancel"


def test_mains_must_be_continuously_on():
    started = datetime.now(UTC)
    assert same_mains_session(
        SimpleNamespace(state="on", last_changed=started), started
    )
    assert not same_mains_session(
        SimpleNamespace(state="on", last_changed=started + timedelta(seconds=1)),
        started,
    )
    assert not same_mains_session(
        SimpleNamespace(state="off", last_changed=started), started
    )
    assert not same_mains_session(None, started)
