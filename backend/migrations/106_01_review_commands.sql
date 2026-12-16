-- 管理员复核命令的幂等回执；复核结果与理由保存在 etl_record_result。
CREATE TABLE review_command (
  review_id BIGINT UNSIGNED NOT NULL,
  actor_id BIGINT UNSIGNED NOT NULL,
  command_key VARCHAR(100) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  request_hash CHAR(64) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
  result_status VARCHAR(32) CHARACTER SET ascii NOT NULL,
  result_version BIGINT UNSIGNED NOT NULL,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  PRIMARY KEY (review_id,actor_id,command_key),
  KEY ix_review_command_actor (actor_id,created_at),
  CONSTRAINT fk_review_command_review
    FOREIGN KEY (review_id) REFERENCES etl_record_result(id) ON DELETE RESTRICT,
  CONSTRAINT fk_review_command_actor
    FOREIGN KEY (actor_id) REFERENCES account(id) ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
