select * from {{ ref('int_cash_ledger') }} where exclusion_reason is not null
