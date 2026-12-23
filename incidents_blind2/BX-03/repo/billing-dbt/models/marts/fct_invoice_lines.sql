{{ config(materialized='incremental', unique_key=['account_id','meter_id','usage_date']) }}
select b.*, p.unit_price, b.quantity * p.unit_price as amount
from {{ ref('int_usage_billable') }} b
join {{ ref('price_book') }} p using (meter_id)
{% if is_incremental() %} where b.usage_date >= current_date - 1 {% endif %}
