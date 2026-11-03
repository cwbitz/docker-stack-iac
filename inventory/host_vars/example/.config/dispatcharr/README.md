# Dispatcharr plugin configuration

`plugins.yml` lists the plugins this deployment expects and the settings the
deploy merges into them. It is read by
`roles/hms/tasks/dispatcharr_plugins_tasks.yml` only while
`dispatcharr_plugins_provisioning_enabled: true` is set for the host.

- The plugin **code** is installed by Dispatcharr's plugin manager
  (Plugins -> Find Plugins); a config file cannot install it.
- Only plugins whose `plugin.json` declares `fields` expose provisioning-safe
  settings; the rest keep their own storage and are listed with `settings: {}`.
- Settings are merged, so omitted keys keep whatever the UI has stored.
- The file lives under the hidden `.config/` directory so Ansible's host_vars
  loader does not read it as inventory variables.
