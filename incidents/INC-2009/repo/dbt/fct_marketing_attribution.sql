select session_date, channel, count(*) as sessions
from {{ source('curated', 'customer_sessions') }}
group by 1, 2
