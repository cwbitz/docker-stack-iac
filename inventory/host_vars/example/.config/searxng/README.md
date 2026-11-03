# SearXNG per-host content

The role renders the required minimum (the public base URL and the JSON output
format the n8n Assistant needs) and merges the `*.yml` files of this directory
over it in filename order.

Engine selection belongs here — the defaults contain many engines that are
unreachable from this network:

```yaml
use_default_settings:
  engines:
    keep_only: [duckduckgo, brave, mojeek, wikipedia]
engines:
  - name: duckduckgo
    disabled: false
  - name: brave
    disabled: false
```

Safe search, locale, image proxy and the limiter are equally operator choices.
The role asserts afterwards that `server.base_url` still points at this host's
domain and that the JSON format stays enabled, because the Assistant integration
depends on both.
