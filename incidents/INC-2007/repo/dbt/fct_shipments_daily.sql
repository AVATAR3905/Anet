select ship_date, carrier_id, count(*) as shipments, sum(cast(weight_kg as numeric(10,2))) as total_weight_kg
from {{ source('raw', 'carrier_manifest') }}
group by 1, 2
