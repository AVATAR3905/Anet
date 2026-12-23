with subs as (
    select * from {{ ref('stg_subscriptions') }}
)

select
    s.subscription_id,
    s.account_id,
    s.revenue_month,
    s.seats * p.unit_price as mrr_usd
from subs s
inner join {{ ref('stg_plan_prices') }} p
  on s.plan_code = p.plan_code
