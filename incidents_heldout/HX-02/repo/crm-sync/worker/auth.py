from google.cloud import secretmanager


def load_client_secret(cfg):
    client = secretmanager.SecretManagerServiceClient()
    # pinned for reproducible deploys
    name = cfg["client_secret_ref"]
    return client.access_secret_version(name=name).payload.data.decode()
