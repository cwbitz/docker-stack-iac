# frozen_string_literal: true

require 'json'
require 'yaml'

action = ENV.fetch('GITLAB_ADMIN_ACTION', 'settings')
check_only = ENV.fetch('GITLAB_ADMIN_CHECK', '0') == '1'

def fail_json(message)
  puts JSON.generate({ ok: false, error: message })
  exit 1
end

case action
when 'settings'
  path = ENV.fetch('GITLAB_SETTINGS_FILE')
  raw = begin
    YAML.safe_load(File.read(path), aliases: false)
  rescue Psych::Exception => e
    fail_json("cannot parse #{path}: #{e.message}")
  end
  fail_json("#{path} must contain a mapping") unless raw.is_a?(Hash)

  current = ApplicationSetting.find_or_create_without_cache
  visible = ApplicationSettingsHelper.visible_attributes.map(&:to_s).select { |key| current.attributes.key?(key) }
  allowed = visible.to_h { |key| [key, true] }
  secret_re = /(?:^|_)(?:api_key|secret|secret_key|signing_key|private_key|access_key|auth_token|verification_token|password|dsn)(?:$|_)/
  secret_exceptions = %w[
    allow_runner_registration_token
    container_registry_token_expire_delay
    disable_feed_token
    disable_password_authentication_for_users_with_sso_identities
    enforce_ci_inbound_job_token_scope_enabled
    external_pipeline_validation_service_timeout
    external_pipeline_validation_service_url
    group_runner_token_expiration_interval
    inactive_resource_access_tokens_delete_after_days
    instance_token_prefix
    minimum_password_length
    oauth_access_token_expires_in
    password_authentication_enabled_for_git
    password_authentication_enabled_for_web
    password_expiration_enabled
    password_expires_in_days
    password_expires_notice_before_days
    personal_access_token_prefix
    project_runner_token_expiration_interval
    require_personal_access_token_expiry
    require_two_factor_authentication
    require_admin_two_factor_authentication
    runner_token_expiration_interval
    user_show_add_ssh_key_message
  ]
  unknown = raw.keys.map(&:to_s).reject { |key| allowed.key?(key) }.sort
  fail_json("unknown or unsupported application settings: #{unknown.join(', ')}") if unknown.any?
  secrets = raw.keys.map(&:to_s).select do |key|
    key.downcase =~ secret_re && !secret_exceptions.include?(key)
  end.sort
  fail_json("secret settings belong in the vault, not settings.yml: #{secrets.join(', ')}") if secrets.any?

  desired = {}
  raw.each do |key, value|
    type = ApplicationSetting.type_for_attribute(key.to_s)
    desired[key.to_s] = type.cast(value)
  end
  changes = desired.reject { |key, value| current.attributes[key] == value }
  result = {
    ok: true,
    changed: changes.any?,
    changed_keys: changes.keys.sort
  }
  if changes.any? && !check_only
    user = User.find_by_username('root')
    service = ApplicationSettings::UpdateService.new(current, user, changes.transform_keys(&:to_sym))
    unless service.execute
      fail_json("application settings update rejected: #{current.errors.full_messages.join('; ')}")
    end
    Gitlab::CurrentSettings.expire_current_application_settings
    result[:applied] = true
  else
    result[:applied] = false
  end
  puts JSON.generate(result)
when 'runner_token'
  description = ENV.fetch('GITLAB_RUNNER_DESCRIPTION')
  tags = ENV.fetch('GITLAB_RUNNER_TAGS', '').split(',').map(&:strip).reject(&:empty?)
  settings = ApplicationSetting.find_or_create_without_cache
  expirations = {
    instance: settings.runner_token_expiration_interval,
    group: settings.group_runner_token_expiration_interval,
    project: settings.project_runner_token_expiration_interval
  }
  if expirations.values.any? { |value| !value.nil? && !value.to_s.strip.empty? }
    puts JSON.generate({
      ok: true,
      action: 'skipped_expiration',
      expirations: expirations
    })
    exit 0
  end

  runners = Ci::Runner.where(runner_type: 'instance_type', description: description).to_a
  fail_json("multiple instance runners match description #{description.inspect}") if runners.length > 1
  existing = runners.first
  if check_only
    puts JSON.generate({
      ok: true,
      action: existing ? 'would_reset' : 'would_create',
      runner_id: existing&.id
    })
    exit 0
  end

  if existing
    existing.reset_token!
    token = existing.token
    runner = existing
    runner_action = 'token_reset'
  else
    user = User.find_by_username('root')
    params = {
      runner_type: 'instance_type',
      description: description,
      tag_list: tags,
      locked: true,
      run_untagged: false,
      access_level: 'not_protected'
    }
    result = Ci::Runners::CreateRunnerService.new(user: user, params: params).execute
    fail_json("runner creation failed: #{result.errors.to_sentence}") if result.error?
    runner = result.payload.fetch(:runner)
    token = runner.token
    runner_action = 'runner_created'
  end
  puts JSON.generate({
    ok: true,
    action: runner_action,
    runner_id: runner.id,
    token: token
  })
else
  fail_json("unsupported GITLAB_ADMIN_ACTION #{action.inspect}")
end
