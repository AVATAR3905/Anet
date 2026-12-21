{{ config(materialized='table') }}

select
    order_date,
    sum(net_revenue) as daily_revenue,
    count(distinct order_id) as orders
from {{ ref('fct_revenue') }}
group by order_date
