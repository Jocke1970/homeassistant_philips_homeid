"""Conservative, opt-in mains shutdown for the HD9285."""

from datetime import datetime
from typing import Any

RUNNING = frozenset({"cooking", "maintain", "precook", "pause", "user_action"})


def verified_standby(props: dict[str, Any], power_on: bool) -> bool:
    """Require independent cloud and NCP standby, regardless of drawer."""
    return (
        power_on is False
        and props.get("connected") is True
        and props.get("hd9285_ncp_ready") is True
        and props.get("productState") == "standby"
        and props.get("shadow_power_on") is False
        and props.get("hd9285_ncp_status") == "standby"
    )


class CompletionTracker:
    """Recognize a completed program in the same live NCP session."""

    def __init__(self) -> None:
        self.session: float | None = None
        self.running = False
        self.finished = False
        self.standby = False

    def reset(self) -> None:
        """Forget observed program evidence."""
        self.running = self.finished = self.standby = False

    def observe(self, props: dict[str, Any], power_on: bool) -> str:
        """Return arm, cancel or hold; never arm from initial standby."""
        session = props.get("hd9285_session_at")
        if (
            session is None
            or props.get("connected") is not True
            or props.get("hd9285_ncp_ready") is not True
        ):
            self.reset()
            self.session = None
            return "cancel"
        changed = session != self.session
        if changed:
            self.reset()
            self.session = session
        status = props.get("hd9285_ncp_status")
        standby = verified_standby(props, power_on)
        airfryer = props.get("airfryer", {})
        if status in RUNNING:
            # The shadow can go off before the final NCP status arrives.
            was_running = self.running
            self.reset()
            self.running = was_running or power_on is True
            return "cancel"
        if self.finished:
            if standby:
                self.standby = True
            elif self.standby or status not in ("finish", "standby"):
                self.reset()
                return "cancel"
            return "hold"
        if self.running and (
            status == "finish" or (standby and airfryer.get("cur_time") == 0)
        ):
            self.running = False
            self.finished = True
            self.standby = standby
            return "arm"
        # A shadow/NCP transition may deliver standby in either order.
        if status not in ("standby", "finish"):
            self.running = False
        return "cancel" if changed else "hold"


def same_mains_session(state: Any, switched_at: datetime | None) -> bool:
    """Never cut a plug which was switched or became unavailable meanwhile."""
    return (
        switched_at is not None
        and state is not None
        and state.state == "on"
        and state.last_changed == switched_at
    )
