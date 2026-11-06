# SearXNG per-host content

The role renders no settings file content: `settings.yml` is assembled entirely
from the `*.yml` files of this directory, merged in filename order. The public
base URL is not a settings key — it is rendered into `.env` as
`SEARXNG_BASE_URL`, which the image reads over the default.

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
`engines.yml` also carries `search.formats` with `json`: the n8n Assistant
searches through it, and the role asserts it after the merge.
