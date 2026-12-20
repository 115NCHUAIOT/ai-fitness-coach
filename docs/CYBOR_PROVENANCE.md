# Cybor source provenance

The CyborAgent source snapshot is preserved in `app/integrations/cybor_agent`.
No license was included in that snapshot; permission to reuse or distribute it
must be established with its rights holder.

The CyborAssistant snapshot is preserved in `app/integrations/cybor_assistant`.
Its nested source licenses remain in place. Its documentation states that the
Wav2Lip open-source weights are restricted to personal, research, and
non-commercial use and must not be redistributed; commercial use requires
separate permission. The LiveTalking code license does not grant rights to the
model weights. Check the upstream terms before use.

The CyborAssistant WebUI is mounted as the main application UI and its local
avatar/chat frontend is reused. The S2S and avatar services are not configured
in this checkout, so the page currently displays a static portrait and the
real speech/lip-sync pipeline has not been verified. CyborAgent source remains
preserved under `app/integrations/cybor_agent`; its programming-tutor runtime is
not wired to the fitness-coach conversation. Runtime model weights are external
to this repository.
