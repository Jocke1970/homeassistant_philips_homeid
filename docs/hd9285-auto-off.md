# HD9285 – automatic mains shutdown (2026.12.4b2)

In Settings → Devices & services → Philips HomeID → Configure, select
the HD9285's **external smart plug** (not the Philips appliance power
switch), enable automatic mains shutdown, and choose a delay from 5 to 60
minutes (default 15). Disabled by default: no switch is controlled until
explicitly configured.

A completed program observed during the current connection starts the timer.
A new program/activation, disconnect, manual control command, or loss of the
mains session cancels the pending shutdown. A restart or integration reload
does not restore the timer. At expiry a fresh independent NCP and shadow
standby confirmation is required; a failed check cancels instead of cutting
power. No cooling state is inferred or measured. Only enable if a timed
mains shutdown is appropriate for the appliance and smart plug.

New entities:
- Verified standby (binary sensor): independent of drawer.
- Automatic shutdown time (timestamp sensor): pending deadline, or unknown.

The activation-ready sensor and Wake-up v3 retain the drawer/error checks.
An open drawer does not prevent verified standby or mains-off, but must be
closed for remote wake/start. The Premium Card 2026.12.0b11 can use
`verified_standby_sensor` and `auto_off_deadline_sensor` in its configuration.
