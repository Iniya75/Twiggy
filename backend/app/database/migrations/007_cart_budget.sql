-- Phase 5: the spending limit stated for the current order, kept with the cart so that a later
-- request cannot drop or loosen it by leaving it out. Additive; no data is changed.
ALTER TABLE carts ADD COLUMN request_budget DECIMAL(10, 2) NULL;
