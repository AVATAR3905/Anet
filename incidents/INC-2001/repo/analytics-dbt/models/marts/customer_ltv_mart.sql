{{ config(materialized='table') }}

select
    o.customer_id,
    c.segment,
    min(o.order_date) as first_order_date,
    sum(o.amount) as lifetime_value,
    count(*) as order_count
from {{ ref('fct_orders') }} o
left join {{ source('raw', 'customers') }} c on c.customer_id = o.customer_id
group by 1, 2
