# Playbooks — one file per failure class

A playbook is **data, not code**. The engine (`sentinel/playbooks/loader.py`) loads every
`*.toml` file in this folder, plus any folder passed with `--playbooks`. To add a failure
class, drop a new TOML file here; you do not touch the agent.

```toml
id = "my_new_class"                 # unique id, used as failure_class in packages
name = "Human readable name"
domain = "Short failure-domain label"
description = "What this class covers"

[classify]                          # triage: which classes are plausible for this signal
patterns = ["regex", "..."]         # generic error-family regexes (case-insensitive)

[[hypotheses]]
id = "short_id"
statement = "One-sentence hypothesis the agent tries to confirm or refute"
cause_kind = "change"               # change | external | source_data | internal
change_types = ["config", "infra"]  # change types that can cause it (for cause_kind=change)
support_patterns = ["regex", ...]   # evidence text that supports it
refute_patterns  = ["regex", ...]   # evidence text that argues against it
features = { change_config = 2.0 }  # computed signals that support it (see features.py)
refute_features = { status_event_overlap = 1.0 }
missing_if_absent = ["what an engineer should fetch if this hypothesis can't be tested"]

  [[hypotheses.probes]]             # extra read-only tool calls to test this hypothesis
  tool = "search_logs"
  args = { pattern = "OOM|memory", components = "{upstream}" }

  [hypotheses.remediation]
  kind = "config_change"            # code_change | config_change | infra_change | permission_change |
                                    # data_correction | wait | escalate | no_action
  summary = "Template with {cause_component}, {change_id}, {target}"
  actions = ["..."]
  risks = ["..."]
  validation = ["..."]
  rollback = ["..."]
```

Placeholders available in probe arguments: `{component}` (signal component), `{first_affected}`,
`{upstream}` (list of upstream nodes), `{onset}`, `{window_start}`, `{window_end}`.

Available features, computed generically by `sentinel/analysis/features.py`:
`error_logs, failed_runs, metric_anomaly, volume_drop, volume_spike,
runs_succeeded_but_anomalous, change_in_window, change_commit, change_config, change_infra,
change_iam, change_deploy, change_schema, change_dependency, change_feature_flag,
change_identifier_overlap, schema_change_detected, status_event_overlap, source_data_deviation,
weekly_pattern_consistent, recovered, no_error_logs, no_changes_in_window, past_incident_match`.

Patterns describe *families* of failure text, such as "HTTP 429 / throttling". They never
describe a particular incident, table or error string from the practice set.
