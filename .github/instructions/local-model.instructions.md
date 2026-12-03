---
applyTo: "local-model/**"
---

# Local model changes

- Preserve explicit consent before fetching model weights. Keep model assets pinned by published revision, file size and SHA-256; keep license and source provenance in the existing manifest.
- Keep browser inference on the device; do not add an external fallback or weaken the content security policy. Never send the prompt or answer to telemetry. Do not add owner or tool execution to this screen.
- Preserve keyboard focus, accessible labels, Turkish default / English option and layout at 320 px. For UI changes use `local-model/locale-proof.mjs`; when behavior or assets change, run the existing real Chromium model proof as well. Report fixture and real inference results separately.
