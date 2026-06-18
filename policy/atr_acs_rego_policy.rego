package atracs_rego

default allow = false

allow {
  not input.prompt_injection_detected
  not input.system_token_injection_detected
  not input.tool_consent_bypass_detected
  not input.credential_leak_detected
}
