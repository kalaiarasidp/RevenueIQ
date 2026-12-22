with params as ({{ snapshot_parameters() }})
select string_agg(source_name||' '||feed_status||' through '||
       coalesce(complete_through::text,'unknown'),', ' order by source_name)
       filter(where not complete) as provisional_reason
from {{ ref('int_snapshot_feeds') }} join params using(cutoff_at,known_at)
