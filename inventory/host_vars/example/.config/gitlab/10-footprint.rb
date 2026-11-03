# GitLab omnibus configuration: cap Puma web workers and Sidekiq concurrency to
# the host's CPU/memory budget. Appended after the required minimum, so a later
# assignment wins.
puma['worker_processes'] = 2
sidekiq['max_concurrency'] = 10
