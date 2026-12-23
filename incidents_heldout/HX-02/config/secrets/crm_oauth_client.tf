resource "google_secret_manager_secret" "crm_oauth_client" {
  secret_id = "crm-oauth-client"
  replication { auto {} }
  rotation {
    rotation_period    = "7776000s"
    next_rotation_time = "2026-12-16T09:30:00Z"
  }
  topics { name = google_pubsub_topic.secret_rotation_events.id }
}

module "crm_oauth_rotator" {
  source                    = "../modules/oauth-rotator"
  secret_id                 = google_secret_manager_secret.crm_oauth_client.id
  revoke_previous_on_rotate = true
}
