-- D-117 (owner 12-15): the app's daily AI limit goes from $10 to $15. Per-carpenter limits (D-11) unchanged.
alter table billing.limits alter column daily_usd set default 15;
update billing.limits set daily_usd = 15, updated_by = 'D-117 migration', updated_at = now() where id = 1 and daily_usd = 10;
