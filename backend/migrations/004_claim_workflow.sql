-- Immutable private contact/material payloads share the claim transaction.
CREATE TABLE private_claim_payload (
  object_key VARCHAR(80) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
  payload JSON NOT NULL,
  created_by BIGINT UNSIGNED NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  CONSTRAINT fk_private_claim_actor FOREIGN KEY (created_by) REFERENCES account(id) ON DELETE RESTRICT
) ENGINE=InnoDB;

ALTER TABLE claim_application
  ADD submission_hash CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NULL,
  ADD supplement_requested BOOLEAN NOT NULL DEFAULT FALSE,
  ADD supplement_reason VARCHAR(1000) NULL;

CREATE TABLE claim_command (
  claim_id BIGINT UNSIGNED NOT NULL,
  actor_id BIGINT UNSIGNED NOT NULL,
  command_key VARCHAR(100) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  request_hash CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  result_status VARCHAR(32) CHARACTER SET ascii NOT NULL,
  result_version BIGINT UNSIGNED NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (claim_id,actor_id,command_key),
  CONSTRAINT fk_claim_command_claim FOREIGN KEY (claim_id) REFERENCES claim_application(id) ON DELETE RESTRICT,
  CONSTRAINT fk_claim_command_actor FOREIGN KEY (actor_id) REFERENCES account(id) ON DELETE RESTRICT
) ENGINE=InnoDB;
