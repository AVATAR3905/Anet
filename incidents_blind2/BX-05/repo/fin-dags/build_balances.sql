create or replace table finance.ledger_balances_ytd as
select account_id, sum(if(direction='D', amount, 0)) as ytd_debits, sum(if(direction='C', amount, 0)) as ytd_credits
from raw.ledger_entries
where posted_at >= timestamp('2025-12-01')  -- fiscal year starts 1 Dec
group by account_id
