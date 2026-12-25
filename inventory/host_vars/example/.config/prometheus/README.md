# Prometheus per-host content

The role renders only `global` (the scrape/evaluation cadence the dashboards
derive their rate windows from). Every job, rule file and target is yours:

- `prometheus.yml` — the reference job set (`scrape_configs`, `rule_files`).
  It is rendered as a Jinja template with the inventory variables available
  (for example `instance: "grafana.{{ domain_name }}"`). Declare the jobs this
  host needs; a job you restate in another file replaces the earlier one
  (entries are matched by `job_name`).
- `targets.d/*.yml` — Prometheus `file_sd` target files, copied verbatim into the
  stack and picked up by prefix: `node-*.yml`, `zfs-*.yml`, `crowdsec-*.yml`.
- `rules/*.yml` — recording/alerting rules, loaded from `/etc/prometheus/rules`
  and copied verbatim (Prometheus templating syntax such as `{{ $labels }}`
  stays literal).

Enabling a container in `apps.observability.*` starts it but does not wire a
scrape job for it: add the job here.
