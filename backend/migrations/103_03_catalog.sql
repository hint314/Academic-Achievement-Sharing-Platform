ALTER TABLE research_field ADD COLUMN edit_version BIGINT UNSIGNED NOT NULL DEFAULT 1;
ALTER TABLE achievement ADD INDEX ix_catalog_candidates (achievement_type,year,title(24));
