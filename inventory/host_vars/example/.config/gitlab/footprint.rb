puma['worker_processes'] = 2
sidekiq['max_concurrency'] = 10
prometheus_monitoring['enable'] = false
gitlab_rails['prometheus_monitoring_enable'] = false
registry['enable'] = false
gitlab_rails['backup_keep_time'] = 2592000
gitlab_rails['usage_ping_enabled'] = false
