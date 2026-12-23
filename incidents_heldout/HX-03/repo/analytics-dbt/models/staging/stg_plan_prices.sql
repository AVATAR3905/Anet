select
    plan_price_id,
    plan_code,
    unit_price,
    currency,
    effective_from,
    effective_to
from {{ source('billing', 'plan_prices') }}
