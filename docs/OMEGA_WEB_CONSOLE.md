# OMEGA local web console

Run the existing backend on a trusted, local machine. Open http://127.0.0.1:8080/omega-console (or the configured port). This route is restricted to direct IPv4 loopback requests, exact local Host and no common forwarding headers. Do not expose the backend via a public reverse proxy. No private keys or API keys are delivered to the browser.

The acceptance view uses the existing signed-evidence gate without independently provisioned acceptance keys; it must not confer production acceptance. The model list shows configuration only. The offline Ebced tool implements a limited classical numeric sum inspired by reviewed ANNEM archive materials, not a complete port of V7 or a language model.

The task composer exports a JSON draft, not an executed task. To submit a real request, the already-authorized native Owner/Device signing client must provide a fresh JSON envelope with a string body (exact signed UTF-8 JSON) and the six X-Omega-* proof headers defined in docs/OWNER_DEVICE_API_V1.md. The browser submits only to the same-origin existing signed endpoint, on explicit approval. No browser signer, enrollment, key export, auto-send, retries or automatic cloud fallback. External provider envelopes must have signed allow_external=true. The backend remains the authority on both signatures, replay and provider configuration.

Live provisioning, Android handoff, actual paid model calls, V7 full integration and production deployment are not part of this PR.


## ANNEM V7 numerical subset
The eight table descriptors and AIN/BIN vectors are copied from the reviewed V7 archive. Its deterministic embedding, RMSNorm and group-limited MoE gate/top-k routing are adapted without personal input or embedded historical data. The console rejects unsupported characters and inputs over 256 letters instead of silently dropping or sampling them. The gate weights total 2.5 as in the source. The additional RoPE and causal attention subset uses the V7 ropeData/attentionPack/softmax formulas, with explicit future-mask, normalization, norm and output checks. The deterministic expert FFN (routed and shared experts, SiLU and residual) and bounded ascending Kabir decomposition are adapted from ANNEM V7. No trained weights, decoder, full classical method set or complete V7 hash is claimed. The math runs entirely in the browser, without network or credentials. Node tests execute the actual inline numerical module, alongside existing Python signed API tests.

Source: ANNEM / tek_ana_ebced_ai_kaynak_motoru_v7.html (numerical functions only; no archived personal data). The new attention path is bounded by the existing 256-letter limit. The offline console reports computed numerical invariants, not a model inference or production acceptance.
