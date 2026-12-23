{{ config(materialized='table') }}

select
    u.account_id,
    u.meter_id,
    u.usage_date,
    sum(u.quantity) as quantity
from {{ ref('stg_usage_events') }} u
join {{ ref('int_account_status') }} a on a.account_id = u.account_id
where a.status not in (select status from {{ ref('excluded_account_statuses') }})
group by 1, 2, 3
