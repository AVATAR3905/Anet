{{ config(materialized='incremental', unique_key='order_line_id', partition_by={'field': 'order_date', 'data_type': 'date'}) }}

with lines as (
    select order_line_id, order_id, order_date, sku, quantity, unit_price, promo_code
    from {{ source('raw', 'order_lines') }}
    {% if is_incremental() %}
    where order_date >= date_sub(current_date(), interval 1 day)
    {% endif %}
),

promos as (
    select promo_code, discount_pct, campaign_id
    from {{ source('raw', 'promotions') }}
)

select
    l.order_line_id,
    l.order_id,
    l.order_date,
    l.sku,
    l.quantity * l.unit_price * (1 - coalesce(p.discount_pct, 0)) as net_revenue,
    p.campaign_id
from lines l
left join promos p on p.promo_code = l.promo_code
