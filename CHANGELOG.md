# Changelog

## 0.2.0

- NTHU's login page now uses Cloudflare Turnstile, which broke the automatic login of 0.1. You
  now log in in your own browser and paste the session cookie into `eeclass login`.
- The tool no longer asks for or stores your password. `eeclass forget-password` deletes the
  one saved by 0.1. `eeclass setup` and `eeclass logout --forget` are gone.
- The captcha reader is gone, so the install is much smaller and works on current Python versions.
- The repository is now also a Claude Code plugin with an `eeclass` skill.

## 0.1.0

- First version.
