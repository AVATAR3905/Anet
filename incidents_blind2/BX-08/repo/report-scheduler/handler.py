import boto3, structlog
log = structlog.get_logger()
athena = boto3.client('athena', region_name='eu-west-1')
QUERIES = ['ops_daily_orders', 'ops_daily_returns', 'ops_sla_breaches']

def handler(event, ctx):
    for q in QUERIES:
        run_named_query(athena, q, workgroup='reporting')
