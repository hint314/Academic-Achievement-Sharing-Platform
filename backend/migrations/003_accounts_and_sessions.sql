-- Local authentication extends, rather than replaces, the A-1.2 account model.
CREATE TABLE account_credential (
  account_id BIGINT UNSIGNED NOT NULL PRIMARY KEY,
  password_hash VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  CONSTRAINT fk_credential_account FOREIGN KEY (account_id) REFERENCES account(id) ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE auth_session (
  token_hash CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
  account_id BIGINT UNSIGNED NOT NULL,
  csrf_token CHAR(43) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  expires_at DATETIME(6) NOT NULL,
  KEY ix_session_account (account_id),
  KEY ix_session_expiry (expires_at),
  CONSTRAINT fk_session_account FOREIGN KEY (account_id) REFERENCES account(id) ON DELETE RESTRICT
) ENGINE=InnoDB;

CREATE TABLE auth_rate_limit (
  bucket_key CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL PRIMARY KEY,
  window_start DATETIME(6) NOT NULL,
  attempts INT UNSIGNED NOT NULL,
  KEY ix_rate_limit_window (window_start)
) ENGINE=InnoDB;
