"""One-shot, explicitly armed HD9285 shake reminder."""

from typing import Any


class SmartShake:
    """Track only a single observed manual or custom cook in one session."""

    def __init__(self) -> None:
        self.phase = "off"
        self.generation = 0
        self.session: float | None = None
        self.total: int | None = None
        self.recipe: Any = None
        self.temperature: Any = None
        self.deadline = 0.0
        self.pause_sent_at: float | None = None
        self.open_verified = False
        self.last_result = "not_armed"

    @property
    def enabled(self) -> bool:
        return self.phase != "off"

    def cancel(self, reason: str = "cancelled") -> None:
        self.generation += 1
        self.phase = "off"
        self.session = None
        self.total = None
        self.deadline = 0.0
        self.pause_sent_at = None
        self.open_verified = False
        self.last_result = reason

    @staticmethod
    def safe(props: dict[str, Any], power_on: bool) -> bool:
        air = props.get("airfryer", {})
        return (
            power_on is True
            and props.get("connected") is True
            and props.get("shadow_power_on") is True
            and props.get("productState") in ("idle", "active")
            and props.get("hd9285_ncp_ready") is True
            and props.get("hd9285_session_at") is not None
            and air.get("error") == 0
            and props.get("productError") in (0, "0")
            and air.get("preset") == 0
            and air.get("shake") is not True
        )

    def arm(self, props: dict[str, Any], power_on: bool) -> bool:
        if self.enabled:
            return True
        if not self.safe(props, power_on) or props.get("hd9285_ncp_status") not in (
            "idle",
            "setting",
        ):
            return False
        self.generation += 1
        self.session = props["hd9285_session_at"]
        self.phase = "armed"
        self.last_result = "armed"
        return True

    def valid(self, props: dict[str, Any], power_on: bool, now: float) -> bool:
        air = props.get("airfryer", {})
        return (
            self.enabled
            and self.safe(props, power_on)
            and props.get("hd9285_session_at") == self.session
            and (not self.deadline or now < self.deadline)
            and (
                self.total is None
                or (
                    air.get("time") == self.total
                    and air.get("recipe_id") == self.recipe
                    and air.get("temp") == self.temperature
                )
            )
        )

    def observe(self, props: dict[str, Any], power_on: bool, now: float) -> str | None:
        if not self.enabled:
            return None
        if not self.valid(props, power_on, now):
            self.cancel("verification_or_session_lost")
            return None
        air = props["airfryer"]
        status = props.get("hd9285_ncp_status")
        remaining, total, drawer = (
            air.get("cur_time"),
            air.get("time"),
            air.get("drawer_open"),
        )
        if self.phase == "armed":
            if status in ("idle", "setting"):
                return None
            if (
                status == "cooking"
                and drawer is False
                and type(total) is int
                and type(remaining) is int
                and total > 0
                and total / 2 < remaining <= total
            ):
                self.total = total
                self.recipe = air.get("recipe_id")
                self.temperature = air.get("temp")
                self.phase = "tracking"
                self.deadline = 0.0
            elif (
                status == "cooking"
                and drawer is False
                and (remaining is None or remaining == 0)
            ):
                # A first cooking delta can precede the countdown report.
                if not self.deadline:
                    self.deadline = now + 20
            else:
                self.cancel()
        elif self.phase == "tracking":
            if (
                status != "cooking"
                or drawer is not False
                or type(remaining) is not int
                or remaining <= 0
            ):
                self.cancel()
            elif self.total is not None and 0 < remaining <= self.total / 2:
                self.phase = "pausing"
                self.deadline = now + 30
                return "pause"
        elif self.phase == "pausing":
            if status not in ("cooking", "pause") or drawer not in (True, False):
                self.cancel("unexpected_pause_state")
            elif drawer is True:
                if self.pause_sent_at is None:
                    self.cancel("drawer_open_before_pause")
                elif (
                    status == "pause"
                    and props.get("hd9285_status_at", 0) >= self.pause_sent_at
                    and props.get("hd9285_full_status_at", 0) >= self.pause_sent_at
                ):
                    self.open_verified = True
        elif self.phase == "wait_open":
            if status != "pause" or drawer not in (True, False):
                self.cancel()
            elif drawer is True:
                self.phase = "wait_close"
        elif self.phase == "wait_close":
            if status != "pause" or drawer not in (True, False):
                # Native resume or an external action: never issue a second start.
                self.cancel(
                    "already_cooking"
                    if status == "cooking"
                    else "unexpected_drawer_cycle_state"
                )
            elif drawer is False:
                self.phase = "resuming"
                return "resume"
        elif self.phase == "resuming":
            if status != "pause" or drawer is not False:
                self.cancel(
                    "already_cooking"
                    if status == "cooking"
                    else "unexpected_resume_state"
                )
        return None

    def paused(self, now: float, drawer_open: bool = False) -> str | None:
        """Only after our own pause is freshly confirmed."""
        self.deadline = now + 300
        if drawer_open:
            self.phase = "wait_close"
        elif self.open_verified:
            self.phase = "resuming"
            return "resume"
        else:
            self.phase = "wait_open"
        return None
