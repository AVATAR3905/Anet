select
  e.payment_id,
  e.merchant_id,
  m.merchant_name,
  e.currency,
  safe_cast(e.amount_minor as int64) as amount_minor,
  date(e.event_ts) as settlement_date
from {{ source('raw', 'payment_events') }} e
left join {{ source('raw', 'merchant_registry') }} m using (merchant_id)
where e.status = 'CAPTURED'
