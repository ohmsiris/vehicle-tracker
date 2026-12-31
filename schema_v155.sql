-- ---------------------------------------------------------------------------
-- schema_v155.sql -- a motor's nameplate numbers, each in its own column. Run after schema_v9. Safe to run twice.
--
--   Owner, 31 Dec 2026: the big compressor motors need their nameplate details in one table (อะไหล่และสเปค > มอเตอร์คอมเพรสเซอร์).
--   Until now kW, volts, rpm and cos φ could only be typed into the free spec text.
--   machine_parts.motor_kw      the nameplate's kW (empty = shown from motor_hp, to the nearest standard motor size)
--   machine_parts.motor_volts   "380 / 660" (Δ / Y)
--   machine_parts.motor_rpm     1490
--   machine_parts.motor_pf      cos φ, 0.9
-- ---------------------------------------------------------------------------
alter table machine_parts add column if not exists motor_kw numeric;
alter table machine_parts add column if not exists motor_volts text;
alter table machine_parts add column if not exists motor_rpm numeric;
alter table machine_parts add column if not exists motor_pf numeric;
