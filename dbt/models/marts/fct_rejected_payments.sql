-- Kept outside canonical cash until the input conflict/reference is resolved.
select ingestion_batch_id,file_name,row_number,reason_code,
       raw_record->>'source_event_id' source_event_id,
       raw_record->>'invoice_id' invoice_id,raw_record->>'amount_paise' submitted_paise,
       rejected_at
from {{ source('meta','ingestion_rejects') }}
where source_name in ('raw_deliveries','payment_events')
