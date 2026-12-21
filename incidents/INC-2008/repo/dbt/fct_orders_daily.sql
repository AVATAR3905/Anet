select event_date, count(distinct order_id) as orders, countif(is_gift) as gift_orders, sum(order_total) as revenue
from {{ source('curated', 'order_events') }}
group by 1
