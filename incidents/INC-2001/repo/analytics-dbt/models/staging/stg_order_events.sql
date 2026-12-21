{{ config(materialized='incremental', unique_key='event_id', partition_by={'field': 'event_ts', 'data_type': 'timestamp'}) }}

select
    event_id,
    timestamp(event_ts) as event_ts,
    order_id,
    customer_id,
    safe_cast(amount as numeric) as amount,
    currency
from {{ source('raw', 'order_events') }}
{% if is_incremental() %}
where event_ts >= (select timestamp_sub(max(event_ts), interval 3 day) from {{ this }})
{% endif %}
