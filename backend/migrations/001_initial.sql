-- A-1.2 | MySQL 8.0.16+ | UTC

SET NAMES utf8mb4;

SET time_zone = '+00:00';

CREATE TABLE account (
  id BIGINT UNSIGNED NOT NULL PRIMARY KEY AUTO_INCREMENT,
  login_name VARCHAR(100) NOT NULL,
  role ENUM('USER','SCHOLAR','ADMIN') NOT NULL,
  active BOOLEAN NOT NULL DEFAULT TRUE,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  UNIQUE KEY uq_account_login (login_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE institution (
  id BIGINT UNSIGNED NOT NULL PRIMARY KEY AUTO_INCREMENT,
  name VARCHAR(255) NOT NULL,
  external_key VARCHAR(100) NULL,
  parent_id BIGINT UNSIGNED NULL,
  version BIGINT UNSIGNED NOT NULL DEFAULT 1,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  aliases JSON NULL,
  active BOOLEAN NOT NULL DEFAULT TRUE,
  country_region VARCHAR(100) NULL,
  institution_type VARCHAR(60) NULL,
  UNIQUE KEY uq_institution_external (external_key),
  KEY ix_institution_name (name),
  CONSTRAINT fk_institution_parent_id FOREIGN KEY (parent_id) REFERENCES institution(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE research_field (
  id BIGINT UNSIGNED NOT NULL PRIMARY KEY AUTO_INCREMENT,
  code VARCHAR(40) NOT NULL,
  name VARCHAR(100) NOT NULL,
  parent_id BIGINT UNSIGNED NULL,
  taxonomy_version VARCHAR(40) NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  aliases JSON NULL,
  active BOOLEAN NOT NULL DEFAULT TRUE,
  valid_from DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  UNIQUE KEY uq_field_code_version (code,taxonomy_version),
  CONSTRAINT fk_research_field_parent_id FOREIGN KEY (parent_id) REFERENCES research_field(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE data_source (
  id BIGINT UNSIGNED NOT NULL PRIMARY KEY AUTO_INCREMENT,
  name VARCHAR(100) NOT NULL,
  license_status ENUM('PENDING','APPROVED','DENIED') NOT NULL DEFAULT 'PENDING',
  access_policy JSON NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  entry_url VARCHAR(1000) NULL,
  field_mapping JSON NULL,
  schedule JSON NULL,
  enabled BOOLEAN NOT NULL DEFAULT TRUE,
  config_version VARCHAR(60) NOT NULL DEFAULT 'v1'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE statistics_snapshot (
  id BIGINT UNSIGNED NOT NULL PRIMARY KEY AUTO_INCREMENT,
  metric_key VARCHAR(100) NOT NULL,
  definition_version VARCHAR(60) NOT NULL,
  taxonomy_version VARCHAR(40) NOT NULL,
  filters JSON NOT NULL,
  period_start DATE NOT NULL,
  period_end DATE NOT NULL,
  sample_size BIGINT UNSIGNED NOT NULL,
  data_cutoff_at DATETIME(6) NOT NULL,
  result_payload JSON NOT NULL,
  basis_revisions JSON NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  KEY ix_statistics_metric (metric_key,created_at),
  CONSTRAINT ck_statistics_period CHECK (period_start <= period_end)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE scholar (
  id BIGINT UNSIGNED NOT NULL PRIMARY KEY AUTO_INCREMENT,
  name VARCHAR(100) NOT NULL,
  orcid CHAR(19) NULL,
  institution_id BIGINT UNSIGNED NULL,
  version BIGINT UNSIGNED NOT NULL DEFAULT 1,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  chinese_name VARCHAR(100) NULL,
  english_name VARCHAR(255) NULL,
  aliases JSON NULL,
  source_names JSON NULL,
  public_affiliation VARCHAR(500) NULL,
  research_interests JSON NULL,
  homepage_url VARCHAR(1000) NULL,
  identity_evidence_key VARCHAR(512) NULL,
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  UNIQUE KEY uq_scholar_orcid (orcid),
  KEY ix_scholar_name (name),
  CONSTRAINT fk_scholar_institution_id FOREIGN KEY (institution_id) REFERENCES institution(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE achievement (
  id BIGINT UNSIGNED NOT NULL PRIMARY KEY AUTO_INCREMENT,
  achievement_type ENUM('paper','patent','project','award') NOT NULL,
  title VARCHAR(500) NOT NULL,
  abstract_text TEXT NULL,
  year SMALLINT UNSIGNED NULL,
  canonical_key VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin NULL,
  primary_field_id BIGINT UNSIGNED NULL,
  publication_status ENUM('DRAFT','REVIEW_REQUIRED','PUBLISHED','WITHDRAWN') NOT NULL DEFAULT 'DRAFT',
  type_details JSON NOT NULL,
  synthetic BOOLEAN NOT NULL DEFAULT FALSE,
  version BIGINT UNSIGNED NOT NULL DEFAULT 1,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6),
  source_author_names JSON NULL,
  open_access_status ENUM('OPEN','CLOSED','UNKNOWN') NOT NULL DEFAULT 'UNKNOWN',
  published_at DATETIME(6) NULL,
  extensions JSON NULL,
  merged_into_id BIGINT UNSIGNED NULL,
  manual_protections JSON NULL,
  UNIQUE KEY uq_achievement_key (achievement_type,canonical_key),
  KEY ix_achievement_status_year (publication_status,year,id),
  KEY ix_achievement_field (primary_field_id,publication_status),
  CONSTRAINT ck_title CHECK (CHAR_LENGTH(title) BETWEEN 2 AND 500),
  CONSTRAINT ck_published_field CHECK (publication_status <> 'PUBLISHED' OR primary_field_id IS NOT NULL),
  CONSTRAINT fk_achievement_primary_field_id FOREIGN KEY (primary_field_id) REFERENCES research_field(id) ON DELETE RESTRICT,
  CONSTRAINT fk_achievement_merged_into_id FOREIGN KEY (merged_into_id) REFERENCES achievement(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE ingestion_task (
  id BIGINT UNSIGNED NOT NULL PRIMARY KEY AUTO_INCREMENT,
  source_id BIGINT UNSIGNED NOT NULL,
  requested_by BIGINT UNSIGNED NOT NULL,
  run_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  status ENUM('PENDING','RUNNING','PAUSED','SUCCEEDED','FAILED','RETRYING','STOPPED') NOT NULL DEFAULT 'PENDING',
  parameters JSON NOT NULL,
  checkpoint JSON NULL,
  retry_count TINYINT UNSIGNED NOT NULL DEFAULT 0,
  next_retry_at DATETIME(6) NULL,
  heartbeat_at DATETIME(6) NULL,
  progress JSON NULL,
  lease_owner VARCHAR(100) NULL,
  lease_expires_at DATETIME(6) NULL,
  error_code VARCHAR(60) NULL,
  version BIGINT UNSIGNED NOT NULL DEFAULT 1,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  previous_task_id BIGINT UNSIGNED NULL,
  started_at DATETIME(6) NULL,
  finished_at DATETIME(6) NULL,
  scheduled_at DATETIME(6) NULL,
  UNIQUE KEY uq_task_run (run_id),
  KEY ix_task_schedule (status,next_retry_at),
  KEY ix_task_source (source_id,created_at),
  CONSTRAINT ck_retry CHECK (retry_count <= 4),
  CONSTRAINT fk_ingestion_task_source_id FOREIGN KEY (source_id) REFERENCES data_source(id) ON DELETE RESTRICT,
  CONSTRAINT fk_ingestion_task_requested_by FOREIGN KEY (requested_by) REFERENCES account(id) ON DELETE RESTRICT,
  CONSTRAINT fk_ingestion_task_previous_task_id FOREIGN KEY (previous_task_id) REFERENCES ingestion_task(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE audit_log (
  id BIGINT UNSIGNED NOT NULL PRIMARY KEY AUTO_INCREMENT,
  actor_id BIGINT UNSIGNED NULL,
  entity_type VARCHAR(60) NOT NULL,
  entity_id BIGINT UNSIGNED NULL,
  action VARCHAR(60) NOT NULL,
  trace_id VARCHAR(64) NOT NULL,
  details JSON NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  result ENUM('SUCCESS','REJECTED','FAILED') NOT NULL DEFAULT 'SUCCESS',
  KEY ix_audit_entity (entity_type,entity_id,created_at),
  KEY ix_audit_trace (trace_id),
  KEY ix_audit_actor (actor_id,created_at),
  KEY ix_audit_result (result,created_at),
  CONSTRAINT fk_audit_log_actor_id FOREIGN KEY (actor_id) REFERENCES account(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE source_field_mapping (
  id BIGINT UNSIGNED NOT NULL PRIMARY KEY AUTO_INCREMENT,
  source_id BIGINT UNSIGNED NOT NULL,
  source_category VARCHAR(255) NOT NULL,
  field_id BIGINT UNSIGNED NOT NULL,
  rule_version VARCHAR(60) NOT NULL,
  effective_at DATETIME(6) NOT NULL,
  maintained_by BIGINT UNSIGNED NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  UNIQUE KEY uq_source_field_mapping (source_id,source_category,rule_version,field_id),
  CONSTRAINT fk_source_field_mapping_source_id FOREIGN KEY (source_id) REFERENCES data_source(id) ON DELETE RESTRICT,
  CONSTRAINT fk_source_field_mapping_field_id FOREIGN KEY (field_id) REFERENCES research_field(id) ON DELETE RESTRICT,
  CONSTRAINT fk_source_field_mapping_maintained_by FOREIGN KEY (maintained_by) REFERENCES account(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE scholar_portal (
  id BIGINT UNSIGNED NOT NULL PRIMARY KEY AUTO_INCREMENT,
  scholar_id BIGINT UNSIGNED NOT NULL,
  public BOOLEAN NOT NULL DEFAULT TRUE,
  version BIGINT UNSIGNED NOT NULL DEFAULT 1,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  public_bio TEXT NULL,
  UNIQUE KEY uq_portal_scholar (scholar_id),
  CONSTRAINT fk_scholar_portal_scholar_id FOREIGN KEY (scholar_id) REFERENCES scholar(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE achievement_scholar (
  id BIGINT UNSIGNED NOT NULL PRIMARY KEY AUTO_INCREMENT,
  achievement_id BIGINT UNSIGNED NOT NULL,
  scholar_id BIGINT UNSIGNED NOT NULL,
  relation_role ENUM('AUTHOR','INVENTOR','PROJECT_MEMBER','AWARD_RECIPIENT') NOT NULL,
  author_order INT UNSIGNED NULL,
  raw_name VARCHAR(255) NOT NULL,
  institution_id BIGINT UNSIGNED NULL,
  contribution_role VARCHAR(100) NULL,
  is_corresponding_author BOOLEAN NOT NULL DEFAULT FALSE,
  is_equal_contributor BOOLEAN NOT NULL DEFAULT FALSE,
  evidence_source JSON NULL,
  confidence DECIMAL(5,4) NULL,
  reviewed_by BIGINT UNSIGNED NULL,
  UNIQUE KEY uq_contributor (achievement_id,scholar_id,relation_role),
  UNIQUE KEY uq_contributor_order (achievement_id,relation_role,author_order),
  CONSTRAINT ck_author_order CHECK (author_order IS NULL OR author_order >= 1),
  CONSTRAINT ck_relation_confidence CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1),
  CONSTRAINT fk_achievement_scholar_achievement_id FOREIGN KEY (achievement_id) REFERENCES achievement(id) ON DELETE RESTRICT,
  CONSTRAINT fk_achievement_scholar_scholar_id FOREIGN KEY (scholar_id) REFERENCES scholar(id) ON DELETE RESTRICT,
  CONSTRAINT fk_achievement_scholar_institution_id FOREIGN KEY (institution_id) REFERENCES institution(id) ON DELETE RESTRICT,
  CONSTRAINT fk_achievement_scholar_reviewed_by FOREIGN KEY (reviewed_by) REFERENCES account(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE achievement_field (
  achievement_id BIGINT UNSIGNED NOT NULL,
  field_id BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (achievement_id,field_id),
  CONSTRAINT fk_achievement_field_achievement_id FOREIGN KEY (achievement_id) REFERENCES achievement(id) ON DELETE RESTRICT,
  CONSTRAINT fk_achievement_field_field_id FOREIGN KEY (field_id) REFERENCES research_field(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE source_record (
  id BIGINT UNSIGNED NOT NULL PRIMARY KEY AUTO_INCREMENT,
  source_id BIGINT UNSIGNED NOT NULL,
  task_id BIGINT UNSIGNED NOT NULL,
  external_id VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  raw_object_key VARCHAR(512) NOT NULL,
  content_hash CHAR(64) CHARACTER SET ascii NOT NULL,
  license_version VARCHAR(60) NOT NULL,
  rule_version VARCHAR(60) NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  source_url VARCHAR(1500) NULL,
  source_categories JSON NULL,
  last_ingested_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  UNIQUE KEY uq_source_record (source_id,external_id),
  CONSTRAINT fk_source_record_source_id FOREIGN KEY (source_id) REFERENCES data_source(id) ON DELETE RESTRICT,
  CONSTRAINT fk_source_record_task_id FOREIGN KEY (task_id) REFERENCES ingestion_task(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE outbox_event (
  id BIGINT UNSIGNED NOT NULL PRIMARY KEY AUTO_INCREMENT,
  achievement_id BIGINT UNSIGNED NOT NULL,
  aggregate_version BIGINT UNSIGNED NOT NULL,
  event_type ENUM('UPSERT','WITHDRAW') NOT NULL,
  status ENUM('PENDING','PROCESSING','DELIVERED','FAILED') NOT NULL DEFAULT 'PENDING',
  attempts INT UNSIGNED NOT NULL DEFAULT 0,
  available_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  lease_until DATETIME(6) NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  UNIQUE KEY uq_event_version (achievement_id,aggregate_version),
  KEY ix_outbox_delivery (status,available_at),
  CONSTRAINT fk_outbox_event_achievement_id FOREIGN KEY (achievement_id) REFERENCES achievement(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE achievement_revision (
  id BIGINT UNSIGNED NOT NULL PRIMARY KEY AUTO_INCREMENT,
  achievement_id BIGINT UNSIGNED NOT NULL,
  aggregate_version BIGINT UNSIGNED NOT NULL,
  snapshot JSON NOT NULL,
  actor_id BIGINT UNSIGNED NULL,
  reason VARCHAR(1000) NOT NULL,
  rule_version VARCHAR(60) NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  UNIQUE KEY uq_achievement_revision (achievement_id,aggregate_version),
  CONSTRAINT fk_achievement_revision_achievement_id FOREIGN KEY (achievement_id) REFERENCES achievement(id) ON DELETE RESTRICT,
  CONSTRAINT fk_achievement_revision_actor_id FOREIGN KEY (actor_id) REFERENCES account(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE contribution_institution (
  contribution_id BIGINT UNSIGNED NOT NULL,
  institution_id BIGINT UNSIGNED NOT NULL,
  original_name VARCHAR(255) NULL,
  PRIMARY KEY (contribution_id,institution_id),
  CONSTRAINT fk_contribution_institution_contribution_id FOREIGN KEY (contribution_id) REFERENCES achievement_scholar(id) ON DELETE RESTRICT,
  CONSTRAINT fk_contribution_institution_institution_id FOREIGN KEY (institution_id) REFERENCES institution(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE achievement_source (
  achievement_id BIGINT UNSIGNED NOT NULL,
  source_record_id BIGINT UNSIGNED NOT NULL,
  match_method VARCHAR(60) NOT NULL,
  confidence DECIMAL(5,4) NULL,
  reviewed_by BIGINT UNSIGNED NULL,
  source_values JSON NULL,
  PRIMARY KEY (achievement_id,source_record_id),
  UNIQUE KEY uq_source_canonical (source_record_id),
  CONSTRAINT ck_confidence CHECK (confidence IS NULL OR confidence BETWEEN 0 AND 1),
  CONSTRAINT fk_achievement_source_achievement_id FOREIGN KEY (achievement_id) REFERENCES achievement(id) ON DELETE RESTRICT,
  CONSTRAINT fk_achievement_source_source_record_id FOREIGN KEY (source_record_id) REFERENCES source_record(id) ON DELETE RESTRICT,
  CONSTRAINT fk_achievement_source_reviewed_by FOREIGN KEY (reviewed_by) REFERENCES account(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE claim_application (
  id BIGINT UNSIGNED NOT NULL PRIMARY KEY AUTO_INCREMENT,
  portal_id BIGINT UNSIGNED NOT NULL,
  applicant_id BIGINT UNSIGNED NOT NULL,
  request_key VARCHAR(100) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  status ENUM('PENDING_VERIFICATION','PENDING_REVIEW','APPROVED','REJECTED','WITHDRAWN') NOT NULL DEFAULT 'PENDING_VERIFICATION',
  active_portal_id BIGINT UNSIGNED GENERATED ALWAYS AS (CASE WHEN status IN ('PENDING_VERIFICATION','PENDING_REVIEW') THEN portal_id ELSE NULL END) STORED,
  reviewed_by BIGINT UNSIGNED NULL,
  decision_reason VARCHAR(1000) NULL,
  version BIGINT UNSIGNED NOT NULL DEFAULT 1,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  claimed_name VARCHAR(100) NULL,
  claimed_institution VARCHAR(255) NULL,
  contact_object_key VARCHAR(512) NULL,
  verification_evidence JSON NULL,
  reviewed_at DATETIME(6) NULL,
  UNIQUE KEY uq_claim_request (applicant_id,request_key),
  UNIQUE KEY uq_claim_active (active_portal_id),
  KEY ix_claim_queue (status,created_at),
  CONSTRAINT fk_claim_application_portal_id FOREIGN KEY (portal_id) REFERENCES scholar_portal(id) ON DELETE RESTRICT,
  CONSTRAINT fk_claim_application_applicant_id FOREIGN KEY (applicant_id) REFERENCES account(id) ON DELETE RESTRICT,
  CONSTRAINT fk_claim_application_reviewed_by FOREIGN KEY (reviewed_by) REFERENCES account(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE source_record_revision (
  id BIGINT UNSIGNED NOT NULL PRIMARY KEY AUTO_INCREMENT,
  source_record_id BIGINT UNSIGNED NOT NULL,
  task_id BIGINT UNSIGNED NOT NULL,
  run_id CHAR(36) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  content_hash CHAR(64) CHARACTER SET ascii NOT NULL,
  raw_object_key VARCHAR(512) NOT NULL,
  license_version VARCHAR(60) NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  UNIQUE KEY uq_source_revision (source_record_id,run_id,content_hash),
  CONSTRAINT fk_source_record_revision_source_record_id FOREIGN KEY (source_record_id) REFERENCES source_record(id) ON DELETE RESTRICT,
  CONSTRAINT fk_source_record_revision_task_id FOREIGN KEY (task_id) REFERENCES ingestion_task(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE update_record (
  id BIGINT UNSIGNED NOT NULL PRIMARY KEY AUTO_INCREMENT,
  revision_id BIGINT UNSIGNED NULL,
  field_path VARCHAR(255) NOT NULL,
  old_value JSON NULL,
  new_value JSON NULL,
  source_record_id BIGINT UNSIGNED NULL,
  manual_override BOOLEAN NOT NULL DEFAULT FALSE,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  target_type VARCHAR(60) NOT NULL,
  target_id BIGINT UNSIGNED NOT NULL,
  actor_id BIGINT UNSIGNED NULL,
  rule_version VARCHAR(60) NOT NULL,
  KEY ix_update_revision (revision_id,field_path),
  KEY ix_update_target (target_type,target_id,created_at),
  CONSTRAINT ck_update_revision CHECK (target_type <> 'achievement' OR revision_id IS NOT NULL),
  CONSTRAINT fk_update_record_revision_id FOREIGN KEY (revision_id) REFERENCES achievement_revision(id) ON DELETE RESTRICT,
  CONSTRAINT fk_update_record_source_record_id FOREIGN KEY (source_record_id) REFERENCES source_record(id) ON DELETE RESTRICT,
  CONSTRAINT fk_update_record_actor_id FOREIGN KEY (actor_id) REFERENCES account(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE claim_material (
  id BIGINT UNSIGNED NOT NULL PRIMARY KEY AUTO_INCREMENT,
  claim_id BIGINT UNSIGNED NOT NULL,
  material_version INT UNSIGNED NOT NULL,
  object_key VARCHAR(512) NOT NULL,
  submitted_by BIGINT UNSIGNED NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  UNIQUE KEY uq_material_version (claim_id,material_version),
  CONSTRAINT fk_claim_material_claim_id FOREIGN KEY (claim_id) REFERENCES claim_application(id) ON DELETE RESTRICT,
  CONSTRAINT fk_claim_material_submitted_by FOREIGN KEY (submitted_by) REFERENCES account(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE portal_authorization (
  portal_id BIGINT UNSIGNED NOT NULL,
  account_id BIGINT UNSIGNED NOT NULL,
  claim_id BIGINT UNSIGNED NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (portal_id),
  UNIQUE KEY uq_authorization_claim (claim_id),
  CONSTRAINT fk_portal_authorization_portal_id FOREIGN KEY (portal_id) REFERENCES scholar_portal(id) ON DELETE RESTRICT,
  CONSTRAINT fk_portal_authorization_account_id FOREIGN KEY (account_id) REFERENCES account(id) ON DELETE RESTRICT,
  CONSTRAINT fk_portal_authorization_claim_id FOREIGN KEY (claim_id) REFERENCES claim_application(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE etl_record_result (
  id BIGINT UNSIGNED NOT NULL PRIMARY KEY AUTO_INCREMENT,
  source_revision_id BIGINT UNSIGNED NOT NULL,
  rule_version VARCHAR(60) NOT NULL,
  status ENUM('PASSED','ISOLATED','REVIEW_REQUIRED','REJECTED') NOT NULL,
  normalized_payload JSON NOT NULL,
  issues JSON NOT NULL,
  achievement_id BIGINT UNSIGNED NULL,
  reviewed_by BIGINT UNSIGNED NULL,
  review_reason VARCHAR(1000) NULL,
  reviewed_at DATETIME(6) NULL,
  version BIGINT UNSIGNED NOT NULL DEFAULT 1,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  UNIQUE KEY uq_etl_result (source_revision_id,rule_version),
  KEY ix_etl_review (status,created_at),
  CONSTRAINT fk_etl_record_result_source_revision_id FOREIGN KEY (source_revision_id) REFERENCES source_record_revision(id) ON DELETE RESTRICT,
  CONSTRAINT fk_etl_record_result_achievement_id FOREIGN KEY (achievement_id) REFERENCES achievement(id) ON DELETE RESTRICT,
  CONSTRAINT fk_etl_record_result_reviewed_by FOREIGN KEY (reviewed_by) REFERENCES account(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
