# Smart Shake (HD9285)

Optional, one-shot shake reminder for manual cooking and My Presets using
manual mode. Enable the Smart Shake switch after selecting the program and
before pressing Start. The backend tracks the reported cooking countdown,
requests pause at the midpoint and waits for verified drawer opening and
closing. It resumes only an already paused, unchanged cooking session after
fresh NCP and shadow verification. Native auto-resume suppresses a second
resume command.

The switch resets after use, cancellation, connection loss, program end or
Home Assistant restart. A five-minute drawer-cycle timeout cancels automatic
resume; manually resume if desired. Changes to time, temperature, recipe,
errors or a different session cancel the sequence. No cooling detection is
introduced. Wake-up v3 remains unchanged.

Physical verification on the HD9285 is required for this beta.
