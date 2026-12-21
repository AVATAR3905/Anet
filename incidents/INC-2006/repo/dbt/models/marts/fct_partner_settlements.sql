select
    partner_id,
    txn_date,
    currency as settlement_currency,
    sum(amount) as gross_amount,
    count(*) as txn_count
from {{ ref('stg_partner_txn') }}
group by 1, 2, 3
