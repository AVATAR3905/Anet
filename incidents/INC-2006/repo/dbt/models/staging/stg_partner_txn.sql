select
    txn_id,
    trim(partner_id) as partner_id,
    txn_date,
    merchant_ref,
    amount,
    currency,
    region
from {{ source('raw', 'partner_txn') }}
qualify row_number() over (partition by txn_id order by _ingested_at desc) = 1
